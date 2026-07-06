# 原生 Kubernetes 调度器性能对比与代码重构方案 v0.1

## 1. 目标

本文档设计一个用于比较 SZC 位搜索调度原型与原生 Kubernetes 调度器的实验方案，并给出原型系统后续代码重构方案。

目标不是简单证明某个系统“更快”，而是建立一个公平、可复现、可解释的比较框架，回答三个问题：

1. 在相同 workload 和资源约束下，原生 Kubernetes 调度器、Kubernetes 风格基线、SZC 位搜索调度器的调度吞吐和尾延迟差异是多少？
2. 性能差异来自哪里：节点扫描数量、过滤/打分成本、队列等待、绑定路径、API server/etcd 控制面成本，还是调度算法本身？
3. SZC 的位图索引和小候选集打分是否能在保持调度质量的同时显著降低搜索成本？

## 2. 背景依据

Kubernetes 默认调度器的基本路径是：

```text
Filtering -> Scoring -> Binding
```

官方文档说明，kube-scheduler 会先找到满足 Pod 调度要求的 feasible nodes，再对这些节点打分，并选择最高分节点进行绑定。Filtering 阶段负责找可行节点，Scoring 阶段负责排名。参考：Kubernetes Scheduler 文档。

Kubernetes Scheduling Framework 提供插件化扩展点，包括：

```text
QueueSort
PreFilter
Filter
PostFilter
PreScore
Score
NormalizeScore
Reserve
Permit
PreBind
Bind
PostBind
Unreserve
```

官方文档同时说明，每个 Pod 的调度尝试被拆成 scheduling cycle 和 binding cycle，scheduling cycle 选择节点，binding cycle 应用该决策；scheduling cycles 串行运行，binding cycles 可以并发。

Kubernetes 大集群文档中，v1.36 面向的集群规模约束包括：

```text
nodes <= 5,000
pods <= 150,000
containers <= 300,000
```

这与 SZC 研究目标中的 50k - 500k+ 逻辑节点不同。因此对比需要明确：原生 Kubernetes 是生产控制面调度器，SZC 是调度内核与仿真平台。

Kubernetes 还提供 `percentageOfNodesToScore` 进行性能调优。该参数用于在大集群中找到足够 feasible nodes 后提前停止搜索，以平衡调度延迟和调度准确性。默认值会随集群规模线性变化，例如约 100 节点时 50%，约 5000 节点时 10%，自动值下限为 5%。这与 SZC 的位图查询路径形成重要对照：

```text
Kubernetes: 减少需要过滤/打分的节点数
SZC: 用位图索引直接构造高价值候选集合
```

资料来源：

- Kubernetes Scheduler: https://kubernetes.io/docs/concepts/scheduling-eviction/kube-scheduler/
- Scheduler Performance Tuning: https://kubernetes.io/docs/concepts/scheduling-eviction/scheduler-perf-tuning/
- Considerations for Large Clusters: https://kubernetes.io/docs/setup/best-practices/cluster-large/
- Scheduling Framework: https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/

## 3. 对比对象

对比应分三层，不应只比较 SZC 和原生 Kubernetes 两个端点。

### 3.1 SZC bitmap core

当前原型中的位搜索调度内核：

```text
sharded queue
worker pool
bitmap hint
atomic resource reserve
release heap
strategy metrics
```

代表我们希望验证的目标路径：

```text
bitmap query -> small candidate search -> reserve
```

### 3.2 SZC kube-like baseline

当前原型中已有 `kube-like` 策略，模拟 Kubernetes 的核心搜索形态：

```text
scan nodes
filter feasible nodes
score feasible nodes
choose best node
reserve
```

它不是原生 Kubernetes，但可以隔离掉 API server、etcd、watch、binding 等控制面成本，单独比较“搜索范式”的成本。

### 3.3 Native Kubernetes

真实部署的 Kubernetes 控制面与 kube-scheduler。

用于观察完整生产路径成本：

```text
Pod create
API server admission/storage
scheduler queue
Filter/Score
Binding
API server update
Pod scheduled condition
```

原生 Kubernetes 结果包含控制面开销，因此不能直接等同于调度算法内核开销。

## 4. 实验原则

### 4.1 分层比较

实验必须拆成两类：

```text
算法内核对比：
  SZC hash-bitmap vs SZC kube-like

系统端到端对比：
  SZC simulator end-to-end vs native Kubernetes end-to-end
```

这能避免把 Kubernetes 控制面开销误判为调度算法开销。

### 4.2 相同 workload

同一组 workload 必须可以同时导出为：

```text
SZC Task stream
Kubernetes Pod YAML / API objects
```

每个任务至少包含：

```text
id
submit timestamp
duration
cpu request
gpu request
net request 或 annotation
topology / group constraints
priority
```

### 4.3 相同资源模型

Kubernetes 原生资源：

```text
cpu
memory
extended resources, e.g. nvidia.com/gpu
```

SZC 资源：

```text
CPU
GPU
Net
```

需要定义映射：

```text
SZC CPU -> Kubernetes cpu request
SZC GPU -> Kubernetes extended resource nvidia.com/gpu
SZC Net -> Kubernetes annotation 或 extended resource szc.io/net
```

如果 Kubernetes 集群不安装真实 device plugin，可用虚拟节点 capacity 或 scheduler framework 插件模拟 extended resource。

### 4.4 相同节点分布

同一份 cluster profile 同时生成：

```text
SZC node capacity arrays
Kubernetes Node objects / fake Node objects
```

需要保持：

```text
节点数量
CPU/GPU/Net 容量分布
rack/zone label
异构节点比例
稀缺资源节点比例
```

### 4.5 区分调度成功和运行成功

本项目重点是调度决策，不是容器运行。

Kubernetes 对比中可以使用轻量 Pod，例如：

```text
pause container
Never pull image if already present
或 fake workload / scheduler perf harness
```

核心指标应以 Pod 被调度绑定为准，而不是容器真正启动完成。

## 5. 指标体系

### 5.1 通用指标

```text
submitted
accepted
scheduled
failed / unschedulable
dropped
throughput decisions/s
avg scheduling latency
p50 / p95 / p99 / max scheduling latency
queue depth
success rate
```

通用指标定义如下：

| 指标 | 类型 | 计算方式 | 解释与用途 |
|---|---|---|---|
| `submitted` | counter | 进入提交入口的任务/Pod 数 | 衡量压测输入量。SZC 中对应 `Scheduler.Submit*` 调用次数；Kubernetes 中对应 workload runner 发起的 Pod create 数。 |
| `accepted` | counter | 成功进入本系统待调度队列的数量 | SZC 中表示进入 shard queue；Kubernetes 中可近似为 API server 成功接收并持久化的 Pod 数。 |
| `processed` | counter | 完成一次调度尝试的数量 | SZC 中表示 worker 已执行完一次调度决策；Kubernetes 中可用 scheduler attempt 或最终 scheduled/unschedulable 事件推导。 |
| `scheduled` | counter | 成功获得节点绑定/资源预约的数量 | SZC 中表示资源预约成功并进入 release heap；Kubernetes 中表示 Pod 出现 `Scheduled=True` condition 或 `spec.nodeName`。 |
| `failed` / `unschedulable` | counter | 已处理但无法放置的数量 | 用于区分资源不足/约束过强与系统吞吐不足。 |
| `dropped` | counter | 提交侧或队列侧丢弃数量 | SZC 中通常由 queue full 或 scheduler stopped 产生；Kubernetes 对比中通常应为 0，除非 workload runner 主动限流失败。 |
| `throughput decisions/s` | rate | `processed / elapsed_seconds` | 衡量调度决策吞吐。注意固定提交窗口实验里它可能受生成速率限制。 |
| `avg scheduling latency` | latency | `sum(decision_latency) / processed` | SZC 为 `submit timestamp -> decision finished`；Kubernetes 端到端为 `Pod create accepted -> Scheduled condition`。 |
| `p50 / p95 / p99 / max scheduling latency` | latency | 决策延迟样本的分位与最大值 | 衡量尾延迟。P99 是本项目核心约束，必须和 avg 一起看，避免平均值掩盖队列等待、批处理或扫描成本。 |
| `queue depth` | gauge | 当前待处理队列长度 | 判断尾延迟是否来自排队。SZC 为所有 shard channel 长度之和；Kubernetes 可用 scheduler pending queue。 |
| `success rate` | ratio | `scheduled / processed * 100%` | 衡量资源模型和约束下的成功率。若 dropped 很高，还应同时报告 `accepted/submitted`。 |

### 5.2 SZC 内核指标

```text
bitmap_queries
candidates
reserve_probes
avg_probes
strategy_avg_ms
scanned_nodes
scored_nodes
avg_scanned
avg_scored
release_depth
```

SZC 内核指标定义如下：

| 指标 | 类型 | 计算方式 | 解释与用途 |
|---|---|---|---|
| `bitmap_queries` | counter | 调度策略执行位图查询次数 | bitmap 路径的主搜索操作计数。`hash-bitmap`/`round-robin` 通常每次调度约 1 次；`kube-like` 为 0。 |
| `candidates` | counter | 策略给出的候选/探测预算累计值 | bitmap 路径近似为 `probeLimit` 累计；kube-like 中为 scored feasible nodes。 |
| `reserve_probes` | counter | 资源预约阶段实际探测节点次数 | 反映 bitmap hint 是否命中，以及弱一致索引导致的额外探测成本。 |
| `avg_probes` | ratio | `reserve_probes / processed` | 单次调度平均预约探测次数。接近 1 表示候选质量好且资源状态冲突低。 |
| `strategy_avg_ms` | latency | `strategy_filter_ms / processed` | 策略选择阶段平均耗时。kube-like 会包含扫描、过滤、打分时间；bitmap 路径通常接近 0。 |
| `scanned_nodes` | counter | 策略扫描过的节点数量 | kube-like/filter-score 路径的核心成本指标。bitmap 路径通常为 0。 |
| `scored_nodes` | counter | 进入打分阶段的节点数量 | 用于观察 `kube_score_pct`、feasible node 密度和节点规模的关系。 |
| `avg_scanned` | ratio | `scanned_nodes / processed` | 单次调度平均扫描节点数。Kubernetes 风格路径应随节点规模和 score percentage 增长。 |
| `avg_scored` | ratio | `scored_nodes / processed` | 单次调度平均打分节点数。用于和 Kubernetes `percentageOfNodesToScore` 对齐。 |
| `release_depth` | gauge | release heap 中等待释放的运行中任务数 | 近似反映系统当前运行中 workload 数量。若持续增长，说明任务持续时间、提交率和资源容量之间存在压力。 |

### 5.3 Kubernetes 端到端指标

建议采集：

```text
pod create timestamp
scheduled condition timestamp
binding latency
scheduler pending queue length
scheduling attempts
unschedulable count
scheduler_e2e_scheduling_duration_seconds
scheduler_schedule_attempts_total
apiserver request latency
etcd commit latency
```

具体指标名随 Kubernetes 版本可能变化，采集器应允许配置 metric name 和 PromQL。

Kubernetes 端到端指标定义如下：

| 指标 | 类型 | 计算方式 | 解释与用途 |
|---|---|---|---|
| `pod create timestamp` | timestamp | workload runner 记录 API create 成功时间 | 端到端调度延迟起点。若要区分提交成本，还应额外记录请求开始时间。 |
| `scheduled condition timestamp` | timestamp | watcher 观察到 `PodScheduled=True` 的时间 | 端到端调度延迟终点，不等待容器 Running。 |
| `binding latency` | latency | `scheduled condition timestamp - pod create timestamp` | Native Kubernetes 的核心端到端结果，包含 API server、scheduler queue、filter/score、bind update 等成本。 |
| `scheduler pending queue length` | gauge | kube-scheduler pending / active / backoff queue 指标 | 判断 P99 是否由调度器排队引起。 |
| `scheduling attempts` | counter | scheduler attempt 总数及结果标签 | 区分 scheduled、unschedulable、error。 |
| `unschedulable count` | counter | 调度失败或进入 unschedulable queue 的 Pod 数 | 对应 SZC `failed`，但 Kubernetes 可能因重试而出现多次 attempt。 |
| `scheduler_e2e_scheduling_duration_seconds` | histogram | kube-scheduler 暴露的调度周期直方图 | 观察 scheduler 内部耗时，不等同于 workload runner 端到端延迟。 |
| `scheduler_schedule_attempts_total` | counter | kube-scheduler attempt 指标 | 用于核对 watcher 结果和 scheduler 内部结果。 |
| `apiserver request latency` | histogram | API server request duration 指标 | 解释 native Kubernetes 端到端延迟中控制面提交/更新成本。 |
| `etcd commit latency` | histogram | etcd commit/apply 相关指标 | 判断是否由存储层导致尾延迟。 |

### 5.4 调度质量指标

```text
resource utilization
fragmentation ratio
GPU task success rate
CPU-only tasks placed on GPU nodes ratio
rack/zone balance
hotspot concentration
topology spread violation count
```

这些指标不能只看 Kubernetes 默认 metrics，需要从最终 Pod placement 和节点资源占用快照中离线计算。

调度质量指标定义如下：

| 指标 | 类型 | 计算方式 | 解释与用途 |
|---|---|---|---|
| `resource utilization` | ratio | `used_resource / total_resource * 100%`，分别计算 CPU/GPU/Net | 衡量资源池整体利用率。高利用率必须和成功率、碎片化一起看。 |
| `fragmentation ratio` | ratio | 当前实现记录为 `fragmented_nodes / total_nodes * 100%`；可扩展为按剩余资源形状计算 | 表示已被占用但仍残留不可整合资源的节点比例。用于评估小任务是否制造碎片。 |
| `GPU task success rate` | ratio | `scheduled_gpu_tasks / processed_gpu_tasks * 100%` | 衡量 GPU 任务是否被 CPU-only 任务或碎片化挤出。 |
| `CPU-only tasks placed on GPU nodes ratio` | ratio | `cpu_only_on_gpu_nodes / gpu_nodes * 100%` 或按任务 placement 计算 | 稀缺资源污染指标。比例越高，越说明普通任务占用了 GPU 节点。 |
| `rack/zone balance` | distribution | 各 rack/zone 的 scheduled count、used resource、标准差或最大/均值比 | 观察热点和拓扑分布均衡性。 |
| `hotspot concentration` | ratio/distribution | top-N 节点或 rack 承载任务数占比 | 判断哈希、round-robin 或拓扑策略是否造成局部过热。 |
| `topology spread violation count` | counter | 不满足 workload spread/pack 约束的 placement 数量 | 用于和 Kubernetes topology spread / affinity 语义对齐。 |

### 5.5 SZC 运行时 Trace 指标

`-trace_out` 输出的是按时间采样的运行时状态，用于观察负载生成、队列、调度策略和资源状态的动态变化。字段定义如下：

| 字段 | 类型 | 计算方式 | 解释 |
|---|---|---|---|
| `elapsed_ms` | time | `sample_time - run_start` | 采样点相对运行开始的毫秒数。 |
| `timestamp_unix_ns` | timestamp | `sample_time.UnixNano()` | 绝对时间戳，便于和外部系统日志对齐。 |
| `strategy` | label | CLI `-strategy` | 当前运行策略。 |
| `submitted/accepted/processed/scheduled/failed/dropped` | counter | 同通用指标 | 当前采样时刻的累计计数。 |
| `queue_depth` | gauge | 所有 shard channel 长度之和 | 当前排队压力。 |
| `release_depth` | gauge | release heap 长度 | 当前运行中、等待释放的任务数。 |
| `avg_latency_ms` | latency | 累计平均 `submit -> decision finished` | 到当前采样点为止的累计平均调度延迟。 |
| `p99_latency_ms` | latency | sharded reservoir 近似 P99 | 到当前采样点为止的近似尾延迟，用于趋势观察，不作为精确审计值。 |
| `max_latency_ms` | latency | 当前累计最大延迟 | 对偶发极端排队或 STW 抖动敏感。 |
| `scanned_nodes/scored_nodes/bitmap_queries/candidates/reserve_probes` | counter | 同 SZC 内核指标 | 策略内部搜索和预约成本累计值。 |
| `avg_scanned/avg_scored/avg_probes/strategy_avg_ms` | ratio/latency | 对应累计值除以 `processed` | 单任务平均搜索、打分、预约和策略耗时。 |
| `total_cpu/used_cpu/free_cpu/cpu_util_pct` | resource/gauge | node snapshot 聚合 | CPU 资源池状态。 |
| `total_gpu/used_gpu/free_gpu/gpu_util_pct` | resource/gauge | node snapshot 聚合 | GPU 资源池状态。 |
| `total_net/used_net/free_net/net_util_pct` | resource/gauge | node snapshot 聚合 | 网络资源池状态。 |
| `active_nodes` | gauge | 任一资源使用量大于 0 的节点数 | 当前承载任务的节点数量。 |
| `idle_nodes` | gauge | 无资源使用的节点数 | 空闲节点数量。 |
| `full_nodes` | gauge | CPU/GPU/Net 均达到容量的节点数 | 完全耗尽的节点数量。 |
| `fragmented_nodes` | gauge | active 且仍有至少一种资源残留的节点数 | 当前实现的碎片化节点数。后续可按任务需求形状细化。 |
| `fragmented_node_pct` | ratio | `fragmented_nodes / total_nodes * 100%` | 用于时序观察碎片积累/释放。 |
| `gpu_nodes` | gauge | GPU 容量大于 0 的节点数 | 稀缺资源池规模。 |
| `gpu_active_nodes` | gauge | GPU 节点中任一资源被使用的节点数 | GPU 节点活跃程度。 |
| `cpu_only_on_gpu_nodes` | gauge | GPU 节点上 CPU 使用大于 0 且 GPU 使用为 0 的节点数 | CPU-only 工作负载污染 GPU 节点的运行时近似指标。 |
| `cpu_only_on_gpu_pct` | ratio | `cpu_only_on_gpu_nodes / gpu_nodes * 100%` | 稀缺资源污染比例。 |

## 6. 实验矩阵

### 6.1 算法内核对比

在 SZC 内部跑：

```text
strategy=hash-bitmap
strategy=kube-like
strategy=round-robin
```

建议矩阵：

```text
nodes: 5k, 50k, 500k
rate: 10k/s, 50k/s, 100k/s, 500k/s
taskdurms: 10, 100, 1000
workers: 2, 4, 8
shards: 32, 64, 128
kube_score_pct: 5, 10, 50, 100
```

输出：

```text
results_szc_bitmap.csv
results_szc_kube_like.csv
```

目标是量化：

```text
位图路径每次调度的搜索成本
kube-like 路径每次调度的过滤/打分成本
节点规模增长后两者成本曲线
```

### 6.2 原生 Kubernetes 小规模端到端

建议从真实 Kubernetes 可承受范围开始：

```text
nodes: 100, 500, 1000, 5000
pods: 10k - 100k
pod create rate: 100/s, 500/s, 1000/s
percentageOfNodesToScore: default, 10, 50, 100
```

输出：

```text
results_native_k8s_e2e.csv
```

目标是观察：

```text
真实控制面端到端调度延迟
percentageOfNodesToScore 对吞吐和质量的影响
API server/etcd 是否成为瓶颈
```

### 6.3 质量对比

设计三类 workload：

CPU-only:

```text
大量小 CPU 任务
观察吞吐、碎片、热点
```

GPU-mixed:

```text
CPU-only + GPU 任务混合
观察 CPU-only 是否污染 GPU 节点
观察 GPU 任务成功率
```

Topology-sensitive:

```text
带 rack/zone 约束或通信组
观察拓扑 spread/pack 质量
```

## 7. Native Kubernetes 实验环境方案

### 7.1 环境选择

三个层级：

1. kind/k3d 本地小规模。
2. 真实多节点 Kubernetes 集群。
3. scheduler perf / fake cluster harness。

推荐路线：

```text
先用 scheduler perf/fake cluster 做调度器纯性能
再用真实 Kubernetes 做端到端验证
```

原因：

```text
真实 Kubernetes 5000 节点成本高
fake cluster 更适合扩大节点对象规模
真实集群更适合验证端到端控制面瓶颈
```

### 7.2 数据采集

需要三个采集器：

```text
Kubernetes API watcher:
  记录 Pod 创建时间、Scheduled condition 时间、NodeName

Prometheus scraper:
  采集 kube-scheduler、apiserver、etcd metrics

Placement analyzer:
  根据最终 Pod->Node 结果计算资源利用、碎片、拓扑分布
```

### 7.3 Workload 注入

需要一个 workload runner：

```text
读取统一 workload spec
按 rate 创建 Pod
等待 Scheduled condition
记录结果
必要时删除 Pod 回收资源
```

为避免容器运行影响调度实验：

```text
使用 pause image
设置短生命周期 Job 或显式 delete
必要时只观察 scheduled，不等待 running
```

## 8. 代码重构目标

当前原型已具备：

```text
策略接口
Kubernetes 风格对象
kube-like 策略
CSV 输出
大规模 SZC 仿真
```

为了和原生 Kubernetes 公平比较，需要重构为以下模块。

## 9. 代码重构方案

### 9.1 统一 workload 模型

新增包：

```text
pkg/workload
```

核心类型：

```go
type WorkloadSpec struct {
    Name       string
    Seed       int64
    Tasks      int
    RunSeconds int
    Rate       int
    Task       TaskDistribution
    Cluster    ClusterProfile
}

type TaskSpec struct {
    ID        uint64
    SubmitAt  time.Duration
    Duration  time.Duration
    CPU       int32
    GPU       int32
    Net       int32
    Group     int
    Labels    map[string]string
}

type ClusterProfile struct {
    Nodes      int
    Groups     int
    Default    ResourceSpec
    Hetero      HeterogeneitySpec
    GPUNodePct  int
    NetNodePct  int
}
```

能力：

```text
GenerateTasks(spec) []TaskSpec
GenerateCluster(spec) []NodeSpec
ExportSZC(...)
ExportKubernetesYAML(...)
```

价值：

```text
同一 workload 同时喂给 SZC 和 Kubernetes
避免两个系统使用不同随机分布
```

### 9.2 统一 benchmark runner

新增包：

```text
pkg/bench
```

接口：

```go
type Runner interface {
    Name() string
    Run(ctx context.Context, spec workload.WorkloadSpec) (Result, error)
}

type Result struct {
    System      string
    Strategy    string
    Metrics     Metrics
    Placements  []Placement
    RawArtifacts []string
}
```

实现：

```text
SZCRunner
KubeLikeRunner
NativeKubernetesRunner
```

其中：

```text
SZCRunner:
  直接调用当前 Scheduler

KubeLikeRunner:
  使用 SZC Scheduler + KubeLikeStrategy

NativeKubernetesRunner:
  通过 Kubernetes API 创建 Pods
  watch Scheduled condition
  拉取 metrics
```

### 9.3 原生 Kubernetes 适配层

新增包：

```text
pkg/kubeclient
```

职责：

```text
加载 kubeconfig
创建 namespace
创建 Node/Pod 或连接已有集群
批量提交 Pod
watch Pod scheduling result
清理 Pod
抓取 scheduler metrics
```

接口：

```go
type Client interface {
    CreatePods(ctx context.Context, pods []corev1.Pod, rate int) error
    WatchScheduled(ctx context.Context, namespace string) ([]PodScheduleEvent, error)
    DeletePods(ctx context.Context, namespace string, selector labels.Selector) error
    ScrapeMetrics(ctx context.Context) (KubeMetrics, error)
}
```

注意：

```text
该包需要 client-go，可能显著增加依赖。
建议单独放在 build tag: k8s 或 cmd/k8sbench。
默认 SZC 核心仍保持轻依赖。
```

### 9.4 Kubernetes YAML 导出

新增：

```text
pkg/kubernetes/export.go
```

能力：

```text
TaskSpec -> corev1.Pod 或轻量 YAML
NodeSpec -> Node manifest / fake node spec
ResourceSpec -> ResourceRequirements
Topology group -> labels / nodeAffinity / topologySpreadConstraints
Net resource -> szc.io/net extended resource 或 annotation
```

这样即使不引入 client-go，也可以先导出：

```text
workload_pods.yaml
nodes.yaml
```

供外部 Kubernetes 环境执行。

### 9.5 指标标准化

新增：

```text
pkg/bench/metrics.go
```

统一字段：

```go
type Metrics struct {
    Submitted int64
    Accepted int64
    Scheduled int64
    Failed int64
    Dropped int64

    Throughput float64
    AvgMs float64
    P50Ms float64
    P95Ms float64
    P99Ms float64
    MaxMs float64

    ScannedNodes int64
    ScoredNodes int64
    BitmapQueries int64
    ReserveProbes int64

    APIServerP99Ms float64
    EtcdCommitP99Ms float64
    SchedulerQueueP99Ms float64

    Utilization UtilizationMetrics
    Fragmentation FragmentationMetrics
    Topology TopologyMetrics
}
```

输出格式：

```text
CSV for spreadsheet
JSON for scripts
Markdown summary for reports
```

### 9.6 新增命令

当前 `cmd/main.go` 已经承担太多职责。建议拆成：

```text
cmd/szc
  当前单机仿真入口

cmd/szcbench
  统一 benchmark runner

cmd/k8sbench
  原生 Kubernetes 对比入口，可用 build tag 或独立 go module
```

命令示例：

```bash
szcbench run --spec workloads/gpu-mixed.yaml --runner szc --strategy hash-bitmap
szcbench run --spec workloads/gpu-mixed.yaml --runner szc --strategy kube-like
k8sbench run --spec workloads/gpu-mixed.yaml --namespace szc-bench --kubeconfig ~/.kube/config
szcbench compare results/*.json --out report.md
```

### 9.7 实验配置文件

新增目录：

```text
experiments/
  native-k8s/
    small.yaml
    medium.yaml
    gpu-mixed.yaml
    topology-sensitive.yaml
```

示例：

```yaml
name: gpu-mixed-50k
seed: 1
cluster:
  nodes: 50000
  groups: 100
  default:
    cpu: 4
    gpu: 0
    net: 100
  gpuNodePct: 5
workload:
  runSeconds: 60
  rate: 50000
  maxCPU: 2
  gpuTaskPct: 10
  maxNet: 20
```

### 9.8 结果分析器

新增：

```text
pkg/bench/analyze
```

功能：

```text
读取 SZC CSV / native K8s JSON
计算横向对比表
生成 Markdown 报告
输出关键结论：
  latency ratio
  throughput ratio
  scanned nodes per decision
  scored nodes per decision
  quality metrics delta
```

## 10. 分阶段实施计划

### Phase 1: 离线公平输入

目标：

```text
统一 workload spec
统一 cluster profile
SZC 与 kube-like 使用完全相同输入
```

交付：

```text
pkg/workload
pkg/bench
cmd/szcbench
```

### Phase 2: Kubernetes YAML 导出

目标：

```text
同一 workload 可导出 Kubernetes Pod YAML
```

交付：

```text
pkg/kubernetes/export.go
workload YAML examples
```

### Phase 3: 原生 Kubernetes runner

目标：

```text
用 client-go 对真实 Kubernetes 创建 Pod、watch Scheduled condition、采集结果
```

交付：

```text
pkg/kubeclient
cmd/k8sbench
```

### Phase 4: 指标与报告

目标：

```text
统一输出 CSV/JSON/Markdown
可以一键比较 SZC bitmap、SZC kube-like、native Kubernetes
```

交付：

```text
pkg/bench/analyze
report generator
```

### Phase 5: 高级质量实验

目标：

```text
GPU 保护
拓扑 spread/pack
碎片率
candidate density
```

交付：

```text
quality metrics
workload suites
research report
```

## 11. 风险与注意事项

### 11.1 原生 Kubernetes 不适合 500k 真实节点直接对比

官方大集群目标是数千节点级别。500k 逻辑节点对 Kubernetes 真实控制面不现实。

解决：

```text
真实 Kubernetes 做 100 - 5000 节点端到端对比
SZC 和 kube-like 做 50k - 500k 算法内核对比
```

### 11.2 控制面成本会淹没调度算法成本

原生 Kubernetes 包含 API server、etcd、watch、admission、binding 等路径。

解决：

```text
分开报告：
  native k8s end-to-end latency
  kube-scheduler metrics
  SZC internal decision latency
```

### 11.3 Pod 创建速率可能成为瓶颈

高 rate 下，kubectl 或 API client 可能先成为瓶颈。

解决：

```text
使用批量 client-go worker
记录 create latency
区分 submit latency 和 schedule latency
```

### 11.4 资源模型不完全等价

SZC 的 Net 是抽象资源，Kubernetes 原生没有完全对应的网络资源调度。

解决：

```text
使用 extended resource szc.io/net
或将 Net 仅用于 SZC/kube-like 算法内核对比
native K8s 端到端先比较 CPU/GPU
```

### 11.5 完整 kube-scheduler 插件链复杂

默认 Kubernetes 可能启用多种插件和策略。

解决：

```text
记录 kube-scheduler 配置
固定 percentageOfNodesToScore
固定 scheduler profile
报告中列出启用插件
```

## 12. 推荐第一步

不要马上接 client-go。

推荐先实现：

```text
pkg/workload
pkg/bench
cmd/szcbench
```

然后跑：

```text
SZC hash-bitmap vs SZC kube-like
```

在同一 workload 下先得到稳定的算法内核差异。

之后再接：

```text
Kubernetes YAML export
native Kubernetes runner
```

这样可以避免一开始就被 Kubernetes 环境、镜像、API server、etcd、权限和 metrics 采集问题拖住。

## 13. 最终设计结论

对比原生 Kubernetes 必须采用三层比较：

```text
1. SZC bitmap core
   验证位搜索调度内核上限

2. SZC kube-like baseline
   验证 Kubernetes 搜索范式在同一内存仿真环境下的成本

3. Native Kubernetes
   验证真实控制面端到端成本
```

代码重构应围绕：

```text
统一 workload
统一 cluster profile
统一 metrics
多 runner
可导出 Kubernetes YAML
可接入 native Kubernetes
可生成对比报告
```

这样才能公平回答：

```text
性能差异到底来自算法搜索路径，还是来自 Kubernetes 控制面？
```

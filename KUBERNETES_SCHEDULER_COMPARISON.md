# Kubernetes 调度器与位搜索调度方案对比 v0.1

## 1. 结论摘要

Kubernetes 默认调度器不满足本项目的核心目标，但它的调度框架可以作为兼容入口或工程参照。

它适合常规生产集群，不适合我们设想的：

```text
50 万级逻辑节点
几十万 decisions/s
P99 < 1ms
强依赖位搜索的调度研究目标
```

更准确地说，本项目不应简单“替代 Kubernetes”，而应采用：

```text
上层兼容 Kubernetes 对象和控制面语义
下层使用专门的 bitmap-indexed scheduling core 做高速决策
必要时将结果回写到 Kubernetes 或仿真控制面
```

## 2. Kubernetes 默认调度模型

Kubernetes 默认调度器采用典型两阶段模型：

```text
Filtering -> Scoring -> Binding
```

调度器先找到 feasible nodes，再对这些节点打分，最后选择最高分节点绑定 Pod。

这个模型非常通用，也适合生产容器编排。但它的核心抽象更接近：

```text
对节点集合执行过滤和打分插件
```

而本项目希望的是：

```text
通过多维位图直接构造候选集合
```

两者的系统路径不同。

Kubernetes 是 filter/score over nodes，本项目目标是 bitmap query + NextK + scoring。

## 3. Kubernetes Scheduling Framework 的价值与限制

Kubernetes Scheduling Framework 提供了丰富的扩展点，例如：

```text
PreFilter
Filter
PostFilter
PreScore
Score
Reserve
Permit
PreBind
Bind
PostBind
Unreserve
```

这些扩展点值得借鉴，尤其是：

- `Filter / Score` 的策略组织方式。
- `Reserve / Unreserve` 的资源一致性处理。
- 多 profile 与插件化配置。
- unschedulable queue 和重试机制。
- priority / preemption。
- affinity、taint/toleration、topology spread 等约束表达。

但它也存在限制：

- 主调度周期围绕单个 Pod 的调度上下文展开。
- 插件通常仍然依附于节点过滤和打分流程。
- 若要实现多维位图索引，插件需要维护一套旁路状态。
- 很难把调度核心完全改造成位图 query engine。
- 高吞吐超大规模场景下，通用控制面抽象会引入额外成本。

因此 Kubernetes 框架适合作为语义和接口参考，不适合作为本项目的高性能调度内核。

## 4. 规模目标不匹配

Kubernetes 当前生产级大规模集群建议通常是数千节点量级。

而本项目目标是：

```text
单仿真 50k - 500k+ 逻辑节点
十万到千万级任务流
亚毫秒级决策
几十万 decisions/s
```

这不是简单调大参数的问题，而是系统目标不同。

Kubernetes 关注完整容器编排控制面：

```text
API server
etcd
watch
controller
kubelet
网络插件
存储插件
安全策略
```

本项目关注调度决策内核：

```text
资源匹配速度
候选搜索质量
超大规模状态压缩
位图索引维护
弱一致索引 + 强一致预约
```

Kubernetes 的生产级完整性对真实集群必要，但对调度算法研究会形成额外负担。

## 5. 搜索方式不匹配

Kubernetes 的性能调优通常围绕减少参与打分的节点数量。

它的方向可以概括为：

```text
少看一些节点，提高速度
```

本项目的方向是：

```text
用索引直接跳到高价值候选，提高速度同时尽量保质量
```

如果将 Kubernetes 的“只看部分节点”方式直接外推到 500k 节点，即使只看 5%，也仍然是 25k 节点量级。

本项目希望一次调度只做：

```text
少量 bitmap words 扫描
8 - 32 个候选节点打分
一次原子资源预约
```

这是两种不同的搜索范式。

## 6. Kubernetes 不满足需求的具体位置

### 6.1 规模上限不匹配

Kubernetes 默认调度器主要面向数千节点生产集群。

本项目面向：

```text
50k - 500k+ 逻辑节点
高频任务流
调度内核级性能研究
```

### 6.2 搜索模型不匹配

Kubernetes：

```text
Filter nodes
Score feasible nodes
Select best node
```

本项目：

```text
Build bitmap query
Bitmap intersection
NextK candidates
Score small candidate set
CAS reserve
```

### 6.3 位搜索不是一等抽象

Kubernetes 可以通过插件维护自定义状态，但它没有把以下结构作为默认调度核心：

```text
CPU bucket bitmaps
GPU bucket bitmaps
Net bucket bitmaps
Topology bitmaps
Hot/cold bitmaps
Candidate density via popcount
NextK over bitmap
```

### 6.4 调度周期并发模型不匹配

本项目需要：

```text
分片队列
多 worker
低锁竞争
弱一致索引
高频原子预约
```

Kubernetes 默认调度器则更偏向单控制面调度循环和插件生命周期管理。

### 6.5 稀缺资源保护不是默认主路径

Kubernetes 可以表达 GPU 等 extended resources，也可以通过 taint、affinity、plugin 等方式保护特殊节点。

但本项目需要把稀缺资源保护放入调度核心：

```text
CPU-only 任务避免污染 GPU 节点
GPU 任务优先在 GPU 资源桶中搜索
GPU 碎片控制
高网络资源节点保护
```

这不是 Kubernetes 默认调度器的主路径。

### 6.6 拓扑质量成本较高

Kubernetes 支持 topology spread、node affinity、pod affinity/anti-affinity 等能力。

但在超大规模场景下，如果仍以节点过滤和打分方式处理拓扑约束，成本和质量之间会出现明显张力。

本项目希望使用：

```text
rack bitmap
zone bitmap
popcount(candidate & rack)
group-level selection
```

通过位操作先做拓扑层筛选，再进入节点级搜索。

### 6.7 反馈机制不够算法化

Kubernetes 有 metrics、events 和调度结果观测，但默认调度器不会围绕以下信号做调度算法自适应：

```text
fragmentation ratio
candidate bitmap density
CAS failure rate
probe length distribution
rack pressure
adaptive K
```

这些是本项目研究所需的一等指标。

## 7. Kubernetes 可借鉴部分

虽然 Kubernetes 默认调度器不满足本项目目标，但有很多设计值得借鉴。

### 7.1 插件生命周期

可以参考：

```text
PreFilter
Filter
Score
Reserve
Unreserve
Bind
```

将本项目内部策略也组织为类似生命周期：

```text
Classify
BuildQuery
Search
Score
Reserve
CommitIndex
Feedback
```

### 7.2 Reserve / Unreserve

Kubernetes 的 Reserve / Unreserve 思路适合借鉴到本项目：

```text
先做内存态资源保留
如果后续失败则回滚
```

这与本项目的 CAS 预约和 release heap 可以结合。

### 7.3 调度约束表达

Kubernetes 的这些概念值得作为接口语义参考：

```text
nodeSelector
nodeAffinity
podAffinity
podAntiAffinity
taints / tolerations
topologySpreadConstraints
priority
preemption
extended resources
```

本项目可以在上层兼容这些概念，再将它们编译为位图查询。

### 7.4 多 profile

Kubernetes 多调度 profile 的思想也适合本项目：

```text
latency-first profile
quality-first profile
gpu-aware profile
topology-aware profile
batch profile
```

不同 profile 可以映射到不同策略和打分权重。

## 8. 与其他调度器的粗略比较

Slurm、YARN、Mesos、Volcano 等系统各有侧重：

- Slurm 更偏 HPC batch、高性能作业管理。
- YARN 更偏大数据资源队列。
- Mesos 曾强调两级调度和 resource offer。
- Volcano 更贴近 Kubernetes batch/gang scheduling。

它们可以作为 workload、队列、gang scheduling 和资源分配语义参考。

但它们大多没有把以下能力作为核心调度内核：

```text
多维资源桶位图
拓扑位图 popcount
小候选集高质量打分
弱一致索引 + 强一致 CAS
自适应 K
稀缺资源污染控制
```

因此它们不直接满足本项目的研究目标。

## 9. 推荐路线

本项目推荐采用双层架构：

```text
Kubernetes-compatible API Layer
  - Pod / Node 风格对象
  - 资源请求语义
  - affinity / topology / priority 等约束表达

Bitmap-indexed Scheduling Core
  - 多维位图索引
  - NextK 候选搜索
  - 小候选集打分
  - 原子资源预约
  - 增量索引更新
  - 自适应反馈
```

这条路线的好处：

- 保留 Kubernetes 生态兼容性。
- 避免被 Kubernetes 默认调度器的节点遍历模型限制。
- 可以独立验证超大规模位搜索调度内核。
- 后续可以选择将结果回写到 Kubernetes、自研控制面或仿真系统。

## 10. 原型系统中的对比实现

为了让工程实验可以直接比较两类搜索范式，原型系统增加了一个 `kube-like` 策略。

该策略不等同完整 kube-scheduler，也不模拟 API server、scheduler cache、插件链、抢占和绑定流程。它只模拟 Kubernetes 默认调度器最核心的性能形态：

```text
从节点集合中扫描
过滤 feasible nodes
对 feasible nodes 打分
选择最高分节点
```

对应 CLI：

```bash
./szc -strategy=kube-like -kube_score_pct=10
```

其中：

- `-kube_score_pct` 对应 Kubernetes `percentageOfNodesToScore` 风格的节点打分比例。
- `-kube_max_feasible` 可以限制最多打分的 feasible nodes，便于做敏感性实验。

原型同时导出如下比较指标：

```text
scanned_nodes
scored_nodes
bitmap_queries
candidates
reserve_probes
avg_scanned
avg_scored
avg_probes
strategy_avg_ms
```

推荐对比实验：

```bash
./szc -nodes=50000 -run_seconds=10 -rate=50000 -strategy=hash-bitmap \
  -shards=64 -workers=4 -qsize=4096 -submit_mode=timeout \
  -out=results_bitmap.csv

./szc -nodes=50000 -run_seconds=10 -rate=50000 -strategy=kube-like \
  -kube_score_pct=10 -shards=64 -workers=4 -qsize=4096 \
  -submit_mode=timeout -out=results_kube_like.csv
```

预期观察：

```text
hash-bitmap:
  bitmap_queries 高
  scanned_nodes / scored_nodes 接近 0
  reserve_probes 很低
  strategy_avg_ms 很低

kube-like:
  scanned_nodes / scored_nodes 随节点规模和 kube_score_pct 增长
  strategy_avg_ms 随节点规模明显上升
  更接近 Kubernetes filter/score over nodes 的成本结构
```

## 11. 最终判断

如果目标是普通容器编排：

```text
Kubernetes default scheduler 足够好。
```

如果目标是普通 Kubernetes 集群增强：

```text
可以写 scheduler plugin / custom scheduler。
```

如果目标是本项目定义的超大规模调度研究：

```text
Kubernetes 默认调度器不满足。
```

本项目应当：

```text
借鉴 Kubernetes 的语义和生命周期；
保留 Kubernetes 风格兼容接口；
独立实现 bitmap-indexed scheduling core。
```

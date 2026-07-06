# SZC — 详细设计与运行流程文档

本文档为 SZC 仿真器的详细设计与运行/分析流程说明，面向维护者与性能调优工程师。包含架构概览、关键数据结构、并发模型、调度决策流程、度量与采样策略、性能分析与建议步骤。

**注意**：仓库中已有简要设计文件 `DESIGN.md`；本文件为补充的更详细实现与工程流程说明。

**目录**
- **架构概览**
- **核心组件与接口**
- **关键数据结构与算法**
- **并发模型与一致性考虑**
- **调度/任务处理流程**
- **指标、采样与统计实现**
- **性能测试与剖析流程**
- **运行与复现实验步骤**
- **已知局限与改进方向**

**架构概览**

- **目标**：在单集群 ≥50k 逻辑节点，总规模 ≥500k 时，保持调度决策对新提交任务的平均响应时间 ≤1ms（目标）。为实现这个目标，系统设计上必须消除不必要的锁、分摊状态与减少 GC/分配开销。
- **高层**：生成器/Kubernetes 适配层（负载，可按数量/速率/持续时间控制）→ 多分片任务队列（shards）→ 每分片的 worker pool → 调度策略接口 → 全局位图索引 + 节点容量数组 + release heap → 采样与统计后端 → 结果导出（CSV）与 pprof。

**核心组件与接口**

- `cmd/main.go`：入口；解析 CLI；组装 `Topology`、`Scheduler`、`Generator`；启动 pprof；触发基准并导出 CSV/trace。
- `pkg/topology/topology.go`：拓扑生成与导入导出（网络节点、链路）；用于模拟网络依赖（可选）。
- `pkg/scheduler/scheduler.go`：调度核心，暴露 `New() / Start() / Submit() / Stats() / P99() / Stop()`。
- `pkg/scheduler/strategy.go`：调度策略接口，暴露 `PlacementStrategy`、`StrategyContext`、`HashBitmapStrategy`、`RoundRobinStrategy`。
- `pkg/scheduler/bitmap_search.go`：组合式位图搜索策略，暴露 `BitmapSearchStrategy`、`CandidateSearcher`、`CandidateScorer`、`PolicyTuner`，用于接入启发式搜索、规则自适应和 DRL 调参层。
- `pkg/kubernetes`：Kubernetes 风格适配层，暴露 `Pod`、`Node`、`Adapter.ApplyNode()`、`Adapter.SubmitPod()`。
- `pkg/index/bitmap_index.go`：并发位图索引，支持 `FindSetFrom(start)`，并提供 `SetBit/ClearBit` 原子操作。
- `pkg/metrics/reservoir.go` + `pkg/metrics/sharded_reservoir.go`：采样实现；提供近似分位计算（quickselect）和分片合并策略。
- `releaseHeap`（在 `scheduler.go`）：单 goroutine 的最小堆（按时间排序）负责延迟释放节点容量，避免为每个任务启动 goroutine 或 sleep。

**关键数据结构与算法**

- 节点容量：
  - `nodeCapacity []int32`（不可变，节点最大并发槽），
  - `nodeUsed []int32`（atomic 读写，当前占用槽）。
  - 通过 `atomic.AddInt32` 进行保守的增减，避免竞争锁。
- 并发位图索引（`BitmapIndex`）：
  - 使用原子 `uint64` words 存储位图；`FindSetFrom(start)` 在位图中快速扫描以找到可能有空槽的节点。
  - 位图仅为提示：若 `FindSetFrom` 命中，仍需检查 `nodeUsed < nodeCapacity` 并尝试 CAS/atomic 保留。
- 调度策略接口（`PlacementStrategy`）：
  - `Select(ctx, task)` 返回 `Placement{StartNode, ProbeLimit}`，用于指定线性探测起点与范围。
  - `StrategyContext` 暴露节点数量、位图查找、容量和用量快照；资源预约仍由调度器统一执行。
  - 默认 `HashBitmapStrategy` 使用无分配 splitmix-like 整数混合从 `taskID` 生成起始点，并优先采用位图命中结果。
  - `RoundRobinStrategy` 用于基线比较和测试自定义策略接入。
- 组合式位图搜索策略（`BitmapSearchStrategy`）：
  - `CandidateSearcher` 负责从位图 hint 中提取小候选集，当前提供 `NextKSearcher`。
  - `CandidateScorer` 负责对候选集打分，当前提供 `BalancedCandidateScorer`，综合资源均衡、碎片和稀缺资源保护。
  - `PolicyTuner` 负责输出 `SearchParams{K, ProbeLimit, Weights}`。静态规则、在线自适应和 DRL 都应通过该接口接入，而不是绕过资源预约。
  - `DRLPolicyTuner` 是 DRL 接入边界：DRL 输出低维动作，例如 K、probeLimit、score weights 或 profile，不直接输出最终节点。
- 释放机制（`releaseReaper`/`releaseHeap`）：
  - 单 goroutine 维护一个基于时间的最小堆（`releaseHeap`），在任务完成时将释放事件 push 进堆并 signal。reaper 负责按时间 pop 并执行 `atomic.AddInt32(&nodeUsed[idx], -1)`，以及在必要时 `SetBit(idx)`。
  - 这样避免了每个任务独立 sleep/goroutine，极大减少 goroutine 数量与上下文开销。

**并发模型与一致性考虑**

- 读多写少的计数使用原子整数，避免互斥锁（mutex）的开销。关键写点：
  - 申请：检查 `used < cap` 后执行 `atomic.AddInt32(&used, 1)`，若新增值超出 capacity 则回退一次 `atomic.AddInt32(&used, -1)`。
  - 释放：`releaseReaper` 执行 `atomic.AddInt32(&used, -1)`。
- 位图更新：当某节点 `nodeUsed >= nodeCapacity` 时在申请路径调用 `bidx.ClearBit(idx)`；当释放使 `nodeUsed < nodeCapacity` 时，在 `releaseReaper` 中调用 `bidx.SetBit(idx)`。
- 竞争窗口说明：在并发高峰时，多个线程可能同时看到 `used < cap` 并都尝试 `AddInt32`，这由回退逻辑修正（小概率失败并无安全性问题）。

**调度/任务处理流程（逐步）**

1. Generator 将 `Task{ID, SubmitTime, Duration}` 按 `taskID % shardCount` 非阻塞地推入对应分片队列（channel，带缓冲）。
   - `Submit`：队列满时立即丢弃，用于极限吞吐测试。
   - `SubmitBlocking`：队列满时等待，用于背压排队测试。
   - `SubmitWithTimeout`：队列满时限时等待，用于大规模场景中限制提交端无限阻塞。
2. 每个分片有若干 worker goroutine，worker 批量 drain（`batchSize`）以减少通道接收开销。
3. 对于单个任务：
   - 调用当前 `PlacementStrategy.Select()` 得到起始索引与探测上限；
   - 在 `probeLimit` 范围内线性探测，检查 `nodeUsed` 与 `nodeCapacity`；尝试原子保留；
   - 若保留成功，必要时 `bidx.ClearBit(idx)` 并向 `releasesHeap` push 释放事件（at = now + duration，包含 CPU/GPU/Net 请求量）；
   - 记录决策延迟（submitTS->now）进入分片采样器（`ShardedReservoir.AddShard(shardID, latency)`），并更新全局计数/总时间/最大值原子字段。
4. ReleaseReaper 按时间序列弹出事件并执行释放与位图恢复。

**统计口径**

- `submitted`：进入 `Scheduler.Submit` 的任务数。
- `accepted`：成功进入 shard 队列的任务数。
- `dropped`：因分片队列已满或调度器已停止而未进入 worker 的任务数。
- `processed`/`count`：worker 已经完成一次调度决策的任务数。
- `scheduled`：成功预约资源并进入释放堆的任务数。
- `failed`：已处理但在探测范围内找不到满足 CPU/GPU/Net 请求的节点。

主程序完成条件使用 `processed + dropped >= submitted`，避免非阻塞提交丢弃任务时等待到固定超时。

**大规模仿真控制**

- `-tasks=N`：按任务数量生成，适合固定规模基准。
- `-run_seconds=N`：按持续时间生成，适合长稳态压测；大于 0 时覆盖 `-tasks`。
- `-rate=N`：限制提交速率；为 0 时尽可能快地提交。
- `-submit_mode=drop|block|timeout`：控制队列满时的提交语义。
- `-batch_size=N`：单个 worker 每次从 channel 收到任务后最多连续 drain 的任务数。较大值提升吞吐，较小值通常降低排队尾延迟。默认 64。
- `-wait_timeout_sec=N`：生成结束后等待调度器处理和队列排空的最长时间。
- CSV 增加 `throughput_s`、`success_rate_pct`、`queue_depth`、`release_depth`，用于区分调度能力、资源容量和提交端压力。
- 高频限速生成器使用 10ms 批量节流，而不是逐任务 sleep；否则在 50k/s 以上目标速率时会被操作系统 sleep 粒度限制，导致实际生成速率严重偏低。

推荐大规模配置（当前机器：20 核、约 13GiB 可用内存）：

```bash
./szc -nodes=500000 -netnodes=10000 -run_seconds=60 -rate=500000 \
  -shards=128 -workers=8 -qsize=8192 -submit_mode=timeout \
  -submit_timeout_ms=10 -taskdurms=10 -strategy=hash-bitmap \
  -out=results_large_500k_500k_60s.csv
```

该配置本地验证结果：约 3000 万任务，吞吐约 491,776 decisions/s，Avg ≈ 0.073ms，P99 ≈ 0.381ms，Max ≈ 7.026ms，dropped=0，failed=0。

**Kubernetes 兼容接口**

- `pkg/kubernetes.Pod` 与 `pkg/kubernetes.Node` 保留 Kubernetes 常见的 `apiVersion/kind/metadata/spec/status` 外形。
- `Adapter.ApplyNode(idx, node)` 将 `Node.Status.Allocatable` 或 `Capacity` 写入仿真器节点容量。
- `Adapter.SubmitPod(pod)` 将 Pod 中所有 container requests 汇总成一次调度任务。
- 支持资源名：`cpu`、`nvidia.com/gpu`、`szc.io/net`。
- 该层不依赖 `client-go`，定位是兼容对象和控制面适配入口；后续可在其上接 watcher/informer。

**指标、采样与统计实现**

- 原实现：单一 `Reservoir`（全局锁），`Add` 与 `Quantile`（quickselect）实现。`Quantile` 通过复制样本并在复制后进行 quickselect，避免修改原始样本数组。
- 新实现：`ShardedReservoir`（每个 scheduler shard 一个 `Reservoir`），`AddShard(shardID, v)` 写入本地分片；一个后台 `mergeLoop` 每隔 `mergeInterval` 将所有分片的 `Snapshot()` 合并到 `merged` 缓冲，`Quantile` 在 `merged` 上计算近似分位。
  - 优势：将写侧锁竞争按分片分散，读取（P99）变为低频操作（读取合并的只读视图）以减少对调度热路径的影响。
- 运行时 trace：`-trace_out=path` 会启动 `sim/timeseries.Recorder`，按 `-trace_interval_ms` 周期写出 CSV。它记录三类信息：
  - 调度计数：`submitted`、`accepted`、`processed`、`scheduled`、`failed`、`dropped`，用于判断输入量、队列接收能力和资源成功率。
  - 搜索成本：`scanned_nodes`、`scored_nodes`、`bitmap_queries`、`candidates`、`reserve_probes` 及其平均值，用于解释 bitmap 路径和 kube-like 路径的成本差异。
  - 资源与碎片化：`cpu/gpu/net` 总量、使用量、利用率，`active_nodes`、`idle_nodes`、`full_nodes`、`fragmented_nodes`、`cpu_only_on_gpu_nodes` 等，用于观察碎片积累和稀缺资源污染。
- trace 字段口径：
  - `fragmented_nodes` 当前定义为“节点已承载任务，且至少一种资源仍有剩余”的节点数。这是运行时近似指标，用于观察趋势；后续可以按任务需求形状升级为“剩余资源无法满足典型任务”的严格碎片化指标。
  - `cpu_only_on_gpu_nodes` 定义为 GPU 容量大于 0、CPU 使用大于 0、GPU 使用等于 0 的节点数，用于近似衡量 CPU-only 任务占用 GPU 节点。
  - `p99_latency_ms` 来自 sharded reservoir 的近似分位，适合趋势对比；精确审计时应保留原始延迟样本或使用更精确直方图。

**性能测试与剖析流程**

1. 本地验证小规模（5k 节点）以快速迭代优化。
2. 中规模（≈5k-10k 节点）用于检查 CPU/锁/内存分布与基线延迟。
3. 大规模（50k+ 节点）用于验证目标延迟和系统伸缩性。

推荐 pprof 采样流程：

```bash
# 构建并在后台运行（示例）
go build -o szc ./cmd
./szc -nodes=50000 -netnodes=10000 -tasks=100000 -shards=64 -workers=4 -qsize=4096 -taskdurms=10 -out=results_large.csv > run_large.log 2>&1 &
# 等待启动并在运行期抓 30s CPU profile
sleep 5
curl "http://127.0.0.1:6060/debug/pprof/profile?seconds=30" -o cpu_large.prof
go tool pprof -top ./szc cpu_large.prof > pprof_large_top.txt
```

注意：pprof 需要在采样期间可达 `:6060`。在快速完成的基准中（程序在 profile 请求前短时间内完成），可能抓不到样本，建议延长任务总量或并行产生持久 CPU 活动，或在基准程序内添加短暂停留以便采样。

**运行与复现实验步骤（详尽）**

1. 准备参数集合（节点数、网络节点、任务数、分片数、worker 数、qsize、taskdurms）。
2. 在 `cmd` 下构建：`go build -o szc ./cmd`。
3. 清理历史产物：`rm -f cpu_*.prof pprof_*.txt run_*.log results_*.csv`。
4. 运行：按上面示例命令启动并确保 pprof 可达。
5. 若需要逐步分析：先中规模跑一遍，观察 `Avg`/`P99`，调整 `shards`、`workers`、`batchSize`、`qsize`，再做大规模。

**已知局限与改进方向**

- `Reservoir`（近似）在分布极端或样本过少时可能偏差大，可考虑自实现轻量 HDR 或 t-digest 风格结构以提高分位精度。
- `ShardedReservoir` 的合并是周期性的，若需要实时的 P99（低延迟更新），考虑：
  - 异步合并频率增高（降低延迟，但增加合并成本）；或
  - 使用 per-shard top-k 索引只合并关键样本以减少合并大小。
- 调度策略：当前为简单的线性探测 + 位图提示；在更复杂的负载/亲和性需求下，可以引入：
  - 基于网络拓扑的节点亲和选择（考虑 `Topology` 中的 network nodes）；
  - 多级位图（按 shard 分配位图片段）以进一步减少探测范围。
- Profiling 问题：快速完成的基准难以采样到足够 CPU 样本；可通过延长持续时间或在关键路径增加少量计算负载来获得可分析的 profile。

**快速问题排查清单**

- 如果 avg 或 p99 显著高于预期：
  - 检查 `nodeUsed`/`nodeCapacity` 是否设置合适（过高并发会导致等待）；
  - 增加 `shards` 与 `workers`，减少 per-worker batchSize 可降低响应延迟；
  - 用 pprof 查看热点：是否在 quickselect/partition（统计）或位图扫描或 release heap？
- 如果 pprof 为空：确认采样请求在程序运行期间发出且 pprof 端口可达；对于短时基准，先增加任务数或延长 profile 秒数。

----
文档位置：已将本文保存为仓库文件 [DESIGN_FULL.md](DESIGN_FULL.md).

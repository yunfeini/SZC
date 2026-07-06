# SZC 集群网络纳管仿真器 设计文档

版本：原型 v0.1

概览
------
- 目标：构建一个可仿真大规模集群网络纳管器原型，支持单集群 ≥50k 逻辑节点、总体规模 ≥500k 节点，网络节点（交换机/路由）≥10k；在十万级任务规模下，调度决策平均响应目标 ≤1ms。
- 当前实现：一个内存级轻量原型（Go），实现分片调度器、拓扑生成、任务生成器、位图索引、采样统计和基准测量。已在本机完成多轮优化并得到初步基线。

需求与约束
----------------
- 规模目标：单集群 ≥50k 逻辑节点，总规模 ≥500k；网络节点 ≥10k。
- 延迟目标：十万级任务规模下新任务调度决策平均响应 ≤1ms。
- 资源约束：避免不必要的开销（无 per-node goroutine、无包级网络仿真、内存紧凑数据结构）。
- 可观测性：内置 pprof、CSV 导出、周期性日志、P99 估算。
- 大规模仿真控制：支持按任务数或运行时长生成负载、提交速率限制、drop/block/timeout 三种提交模式、worker 批处理大小、队列深度与释放堆深度观测。

高层架构
----------
组件：
- 调度器（Scheduler）: 决策核心；实现为分片队列 + 每分片 worker 池 + 批处理，负责任务匹配、资源占用与释放。代码位置：`pkg/scheduler/scheduler.go`。
- 调度策略（PlacementStrategy）: 可插拔节点选择接口；默认策略为 `HashBitmapStrategy`，也提供 `RoundRobinStrategy` 作为基线。代码位置：`pkg/scheduler/strategy.go`。
- Kubernetes 适配层（Kubernetes Adapter）: 提供轻量 `Pod`/`Node` 形状对象，将 K8s 风格资源请求映射为仿真器任务与节点容量。代码位置：`pkg/kubernetes`。
- 拓扑管理器（Topology Manager）: 生成并存储网络节点邻接表，支持导出/导入（JSON），用于模拟交换机/路由关系。代码：`pkg/topology/topology.go`。
- 逻辑/网络节点模型：轻量表示逻辑节点与网络设备（控制面抽象）。代码：`pkg/node/node.go`。
- 任务生成器（Workload Generator）：产生任务（支持持续时长）。代码：`pkg/generator/generator.go`。
- 指标/采样（Metrics）：Reservoir 采样用于估算分位（P99），使用 quickselect 计算分位。代码：`pkg/metrics/reservoir.go`。
- 位图索引（Index）：并发位图用于快速查找有可用容量的节点。代码：`pkg/index/bitmap_index.go`。
- 释放器（Release Queue）：全局最小堆定时释放器，单后台 goroutine 负责按时释放节点资源，替代 per-task goroutine。

关键数据结构与算法
-----------------------
- 分片队列：任务按散列/ID分片到 `shardCount` 个队列，每个 shard 有 `workerCount` 个 worker，减少单队列争用。
- 批量处理（drain）：worker 在取到第一个任务后尝试一次性处理 `batchSize` 个任务，减少循环与调度开销。
- 调度策略接口：`PlacementStrategy.Select` 返回起始节点和探测上限，调度器仍负责资源 CAS 预约，保证策略可插拔但资源一致性集中。
- 无分配整数哈希：默认 `HashBitmapStrategy` 使用 splitmix 类整数混合哈希替代 FNV，避免每次分配与写入缓冲。
- 位图索引：基于原子操作的 `uint64` 数组实现 `FindSetFrom(start)`，支持 `SetBit`/`ClearBit` 并发更新。
- 资源占用：`nodeCapacity[]`（静态）与 `nodeUsed[]`（atomic）追踪节点可用槽位；分配采用有限探测（最多 probeLimit 次）。
- 释放队列（timer heap）：存储 releaseEvent{at,node} 的最小堆，`releaseReaper` 后台 goroutine 按时间顺序弹出并释放槽位。
- 采样统计：Reservoir 采样（大小可配置）近似分位；`Quantile` 采用 quickselect（O(n) 平均）避免每次全排序开销。
- 任务统计：区分 submitted、processed、scheduled、failed、dropped，避免把队列丢弃误判为调度耗时或资源不足。
- 背压提交：`Submit` 为非阻塞丢弃模式，`SubmitBlocking` 等待队列空间，`SubmitWithTimeout` 在限定时间内等待队列空间。

当前实现细节
----------------
- 语言：Go（系统原生并发、低延迟）。
- 模块与主要文件：
  - `cmd/main.go`：入口及运行配置（CLI flags：`-nodes`,`-netnodes`,`-tasks`,`-run_seconds`,`-rate`,`-submit_mode`,`-shards`,`-workers`,`-qsize`,`-batch_size`,`-taskdurms`,`-out`,`-trace_out`,`-strategy`）。
  - `pkg/scheduler/scheduler.go`：分片调度器、位图索引、release heap、无分配哈希、批处理。
  - `pkg/scheduler/strategy.go`：调度策略接口、默认 hash-bitmap 策略、round-robin 策略。
  - `pkg/kubernetes`：Kubernetes 风格对象与适配器，支持 `ApplyNode`/`SubmitPod`。
  - `pkg/generator/generator.go`：任务生成，支持默认任务持续时长。
  - `pkg/topology/topology.go`：随机拓扑生成与 JSON 导出/导入。
  - `pkg/index/bitmap_index.go`：并发位图实现。
  - `pkg/metrics/reservoir.go`：reservoir 采样与 quickselect。
- 运行/调试：内置 pprof（默认端口：6060），并支持 CSV 输出（`-out=path`）。
- 容器化：`Dockerfile` 与 `run_docker.sh`（可选暴露 pprof 端口）。
- 资源模型：任务可请求 CPU/GPU/Net，释放事件会记录完整请求量并在任务持续时间结束后对称释放。
- Kubernetes 资源映射：`cpu` -> CPU slots，`nvidia.com/gpu` -> GPU，`szc.io/net` -> 网络抽象单位。

基准与观测（已做实验）
--------------------------
- 小规模基线：`nodes=5000,tasks=10000`（原型最初）得到 Avg ≈ 5.7 ms, P99 ≈ 8–12 ms。
- 优化后（替换哈希、释放堆、quickselect）中规模测试：`nodes=5000,tasks=20000` 得到 Avg ≈ 1.66 ms, P99 ≈ 2.81 ms。
- 当前大规模调优结果：`nodes=500000,run_seconds=60,rate=500000,shards=128,workers=8,qsize=8192,submit_mode=timeout` 处理约 3000 万任务，吞吐约 49.18 万 decisions/s，Avg ≈ 0.073ms，P99 ≈ 0.381ms，Max ≈ 7.026ms，dropped=0，failed=0。
- 基于 pprof 的热点分析：初始热点集中在 `Quantile` 的全排序与 `reflect/sort`；优化后热点明显下降，剩余 CPU 占用主要在 quantile 的选择/分区逻辑。注意：由于大量 `time.Sleep`/等待，CPU 采样样本总体较少，需在活跃计算期抓取以获取更好火焰图。

已实施的优化（摘要）
----------------------
1. 分片队列与批处理（减少争用与循环开销）。
2. 无分配整数哈希替代 FNV（减少分配和哈希开销）。
3. 全局最小堆定时释放队列替代 per-task goroutine（大量减少 goroutine/create/调度开销）。
4. Reservoir quickselect 替代全排序（减少统计开销）。
5. 并发位图用于快速可用节点查找。
6. 可插拔调度策略接口与 Kubernetes 风格适配入口。
7. 高频负载生成器改为 10ms 批量节流，避免逐任务 sleep 在高 rate 下受系统调度粒度限制。
8. worker 批处理大小改为 `-batch_size` 可配置，默认值降低到 64，用更短的单 worker drain 时间换取更稳定的排队尾延迟。

已知限制与风险
--------------------
- Reservoir 为近似采样，样本不足或分布偏差时估算不稳定；HDRHistogram 更精确但外部依赖需谨慎或自实现。
- 当前实现默认每节点容量为 1，探测上限与策略在高拥塞下会导致丢弃；为生产级需更复杂的资源模型与回退策略。
- 单进程内存上限限制大规模（≥500k 节点）模拟时可能需要分片到多进程或分布式模拟。

后续路线与优先级计划
------------------------
短期（高优先级）
- 实现 per-shard 本地 reservoir，并周期合并到全局（降低锁竞争、统计延迟）。
- 将 P99 计算改为异步/低频（例如每 1-5 秒），避免影响主路径。

中期（中等优先级）
- 位图与索引更进一步优化（位图批量扫描、位图分层、分片 hint）。
- 实现轻量 HDR 或 TDigest 替代 reservoir（可自实现以避免外部网络依赖）。

长期（低优先级）
- 扩展为多进程/分布式仿真（每进程 50k 节点），通过控制面轻量聚合实现 500k+ 级仿真。
- 自动参数扫描工具（shards/workers/batch/qsize/probeLimit）与 CI 的基准化管道。

操作与复现指南
-------------------
快速运行（本地）:
```
make build
./szc -nodes=5000 -netnodes=1000 -tasks=10000 -shards=8 -workers=1 -qsize=1024 -taskdurms=10 -out=results_small.csv
```
抓取 pprof CPU profile:
```
# 程序运行时
curl -sS "http://127.0.0.1:6060/debug/pprof/profile?seconds=15" -o cpu.prof
go tool pprof -http=:8081 ./szc cpu.prof
```

容器化（可选）:
```
docker build -t szc:local .
docker run --rm -p 6060:6060 --cpus=4 -m=4g szc:local -nodes=50000 -netnodes=10000 -tasks=100000 -shards=32 -workers=2 -qsize=2048 -taskdurms=10 -out=results.csv
```

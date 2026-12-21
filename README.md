# SZC 集群网络纳管仿真器 原型（Go）

快速原型：内存级调度器 + 轻量任务生成器，用于基线测量。

运行：
```bash
cd /home/kumo/workspace/SZC
go run ./cmd
```

默认在 `cmd/main.go` 中使用 50000 个逻辑节点和 100000 个任务进行一次性能测量。

Docker 支持：

构建并运行镜像：
```bash
cd /home/kumo/workspace/SZC
docker build -t szc:local .
docker run --rm --cpus=4 -m=4g szc:local
```

或使用脚本：
```bash
./run_docker.sh
```

示例：在容器中运行并暴露 pprof 端口以便性能分析：
```bash
docker build -t szc:local .
docker run --rm -p 6060:6060 --cpus=4 -m=4g szc:local -nodes=50000 -netnodes=10000 -tasks=100000 -shards=32 -workers=2 -qsize=2048
```

程序接受以下可选参数： `-nodes`, `-netnodes`, `-tasks`, `-shards`, `-workers`, `-qsize`, `-taskdurms`, `-out`, `-defcpu`, `-defgpu`, `-defnet`, `-hetero_pct`, `-hetero_mul`, `-groups`, `-max_task_cpu`, `-task_gpu_pct`, `-max_task_net`, `-strategy`, `-rate`, `-run_seconds`, `-submit_mode`, `-submit_timeout_ms`, `-wait_timeout_sec`。

运行输出会区分：
- `submitted`: 生成器提交给调度器的任务数。
- `processed`: worker 实际完成调度决策的任务数。
- `scheduled`: 成功预约资源的任务数。
- `failed`: 已处理但因资源不足未能调度的任务数。
- `dropped`: shard 队列满或调度器停止后被拒绝的任务数。
- `accepted`: 已进入 shard 队列的任务数。
- `queue_depth`: 当前所有 shard 队列积压。
- `release_depth`: 当前等待释放的任务资源事件数。

CSV 导出也包含上述字段，便于区分调度失败和队列丢弃。

大规模仿真建议：
```bash
./szc -nodes=500000 -netnodes=10000 -run_seconds=60 -rate=200000 \
  -shards=128 -workers=2 -qsize=8192 -submit_mode=timeout \
  -submit_timeout_ms=50 -taskdurms=10 -out=results_large.csv
```

`-submit_mode=drop` 适合测极限吞吐和队列溢出，`-submit_mode=block` 适合测真实背压排队，`-submit_mode=timeout` 适合在大规模场景下限制提交端无限等待。

当前机器调优后的推荐大规模配置：
```bash
./szc -nodes=500000 -netnodes=10000 -run_seconds=60 -rate=500000 \
  -shards=128 -workers=8 -qsize=8192 -submit_mode=timeout \
  -submit_timeout_ms=10 -taskdurms=10 -strategy=hash-bitmap \
  -out=results_large_500k_500k_60s.csv
```

在 20 核、约 13GiB 可用内存环境下，该配置处理约 3000 万任务，吞吐约 49.18 万 decisions/s，Avg 约 0.073ms，P99 约 0.381ms，无 dropped/failed。

接口扩展：
- Kubernetes 兼容适配层位于 `pkg/kubernetes`，提供 `Pod`、`Node` 风格对象，以及 `Adapter.ApplyNode`、`Adapter.SubmitPod`。
- 支持的资源名：`cpu`、`nvidia.com/gpu`、`szc.io/net`，数值使用仿真器整数单位。
- 调度策略接口位于 `pkg/scheduler/strategy.go`，实现 `PlacementStrategy` 后可通过 `Scheduler.SetStrategy` 注入。
- 内置策略：`HashBitmapStrategy`（默认）、`RoundRobinStrategy`、`KubeLikeStrategy`。
- CLI 可通过 `-strategy=hash-bitmap`、`-strategy=round-robin` 或 `-strategy=kube-like` 切换内置策略。
- `kube-like` 是用于性能对比的基线策略，模拟 Kubernetes filter/score over nodes 的搜索形态，可用 `-kube_score_pct` 和 `-kube_max_feasible` 控制打分节点比例/上限。

与 Kubernetes 风格基线比较：
```bash
./szc -nodes=50000 -run_seconds=10 -rate=50000 -strategy=hash-bitmap \
  -shards=64 -workers=4 -qsize=4096 -submit_mode=timeout -out=results_bitmap.csv

./szc -nodes=50000 -run_seconds=10 -rate=50000 -strategy=kube-like \
  -kube_score_pct=10 -shards=64 -workers=4 -qsize=4096 \
  -submit_mode=timeout -out=results_kube_like.csv
```

CSV 会导出 `scanned_nodes`、`scored_nodes`、`bitmap_queries`、`reserve_probes`、`avg_scanned`、`avg_scored`、`strategy_avg_ms` 等字段，用于比较 bitmap 查询与 Kubernetes 风格过滤/打分路径的成本。

CI: A basic GitHub Actions workflow is provided at `.github/workflows/ci.yaml` to build, vet and run tests on push/PR to `main`。

Makefile targets: `make build`, `make test`, `make run`。

创建的文件： [Dockerfile](Dockerfile#L1), [.dockerignore](.dockerignore#L1), [run_docker.sh](run_docker.sh#L1)

## 多租户 HPC 函数服务与双侧 Agent 调度

- [研究与实验入口](agent_hpc/README.md)
- [完整研究报告](agent_hpc/paper/report/README.md)
- [调度框架与协商协议](agent_hpc/architecture/README.md)
- [询问范围与请求期限实验](agent_hpc/tensor/horizon/README.md)
- [FDS2FOAM 部署与提交](FDS2FOAM.md)

本分支保留实验源码、配置、文档和复现脚本。原始数据、运行记录和生成的图表未纳入版本控制。文档中指向这些本地产物的链接需在生成相应结果后使用。

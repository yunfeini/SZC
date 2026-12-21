# SZC 双侧 Agent 实验平台

[实验路线与判据](RESEARCH.md) · [本机冒烟报告](evidence/smoke/report.md) · [六输入规则测试](evidence/cross/effects.csv) · [测试记录](evidence/unit.log) · [全量任务清单](evidence/full-plan.json) · [数据审计](../datasets/README.md)

运行入口在 `SZC/agent_hpc/experiments`。所有命令都在本机执行。完整流程包含数值求解、真实模型调用、工业记录分析、应用验收复核、控制实验和两套上游调度仿真。没有向 Slurm 提交作业，也没有把本地应用伪装成历史用户提交的任务。

## 操作

```bash
cd /data4/nyf/workspace/SZC/agent_hpc/experiments
./lab plan
./lab test
./lab verify --out evidence/smoke
# 用空目录名再做一次小测试
./lab smoke --out "$PWD/runs/smoke-$(date +%Y%m%d-%H%M%S)"
# 正式批次，计算量大
LAB_GPU=3 ./lab full --out "$PWD/runs/full-$(date +%Y%m%d-%H%M%S)"
```

- `plan` 输出展开的全量命令、配置和所有策略，不创建输出目录。可用 `--config 文件` 读取另存的完整配置。入口固定为同一工作区。新批次拒绝覆盖已有目录。
- `test` 包含协议故障、工具白名单、残差反例、全量命令接线和真实 SimGrid 测试。冒烟报告不替代单元测试。
- `smoke` 在三份公开输入上各采一轮，覆盖所有策略、模型替换和时间窗。ASlib 及本机历史档案均完整复核。沿用 54 条旧基准求解记录，新增的 Agent 候选独立实测。重放原有调度归档、新跑 AccaSim 前 500 条和四组各 250 个 PAI 作业，另外对 61 份原始快照重新决策和放置。
- `full` 默认六份输入、三次重复、108 条应用侧候选记录、9 条集群模型询问，另有两次预热与 54 次基准求解。SimGrid 扫描 21,600 组配对条件 × 11 种策略，合计 237,600 行。新跑 HPC2N 全文件、七项既有 PAI 调度策略与四项新策略，每项使用相同的 20,000 个作业。旧 PAI 对照固定归档的 58 条模型请求，新的数值函数实验实时调用模型。按以往单轮 PAI 时长推算，应预留数小时，实际时间取决于共享机负载。
- `--rule-only` 可附加到 `smoke` 或 `full`，去掉新实验的模型调用，仍会进行 GPU 数值求解和原始归档复核。模型替换通过 `config.json` 中的 `model` 指定本机已有的 Ollama 模型。更换模型要重新生成独立批次。模型服务启动失败会终止模型批次，单次超时或越权响应按拒绝记账。
- `verify` 校验文件清单、摘要值与完成状态，重新计算报告，对照实际求解记录检查授权、期限、设备互斥、交付数和配对完整性。运行中日志在 `logs/`，状态和每阶段耗时在 `run.json`。只有所有阶段成功且输入代码指纹未变才写完成清单。故障批次保留现场，不与下一批次混用。

## 系统边界

|路径|运行内容|主输出|
|---|---|---|
|[agents.py](agents.py) 和 [measure.py](measure.py)|本机 Ollama 结构化调用。按匿名可用通道做集群选择，提交侧用矩阵统计组合稀疏求解器、重排序、缩放，CPU 和 GPU 分别实测。|probes/requests.jsonl、observations.jsonl、executions.jsonl、prior.json、resident.json、costs.csv|
|[protocol.py](protocol.py) 和 [replay.py](replay.py)|冻结所有可选回复。每次请求只能消费对应方向记录，调度器只能基于历史画像及已到达的状态选择。提交后才读取本轮执行时间、残差和失败结果。|events.jsonl、rounds.csv、outcomes.csv、effects.csv|
|[replay.cpp](replay.cpp)|SimGrid S4U 按实测耗时推进离散事件。一个 CPU 服务通道和一个 GPU 服务通道，通道内串行、跨通道并行。时间线上相同事件去重，结果逐行校验。|每个会话实际启动和完成的模拟时间|
|[traces.py](traces.py) 与 [原有引擎](../pai/README.md)|LangGraph、OR-Tools CP-SAT、AccaSim FirstFit、阿里官方模拟器。读回相同队列，核验逐节点放置和全部启动，再单独做 PAI 闭环。|trace/placement.jsonl、trace_summary.csv、trace/loop.csv、trace/users.csv、reference/firstfit.csv|
|[datasets](../datasets/README.md)|ASlib 原始十折划分，独立检查 SuiteSparse，复核 PED 轨迹和 FDS 验收与网格划分，重建 Slurm 等待区间。|data/aslib_summary.json、data/summary.json、data/ped.csv、data/fds.csv、data/slurm.csv|
|[report.py](report.py)|配对计算、预算合规性、审批和执行一致性复核。|report.md、effects.csv、outcomes.csv、checksums.json|

### 真实调用、受控仿真和历史观测

1. 真实模型在一张 4090 上加载。集群侧只看到可用 CPU、GPU 通道数，选择方向或拒绝。提交侧只看到授权设备和本应用输入统计。由代码生成受限的调用图并检查参数，模型不能改原始残差门槛，也不能运行命令。规则与模型开放相同的设备方向，规则提交侧为 RCM 和按行尺度决定缩放的直接法。模型还可拒绝或选 CPU 迭代法。
2. 先为每份输入分别生成 CPU、GPU 两个潜在响应。准备阶段实际构造变换并检查有限性。随后独立预热两条执行通道，再运行完整数值求解、恢复变量顺序，使用未经变换的 A 和 b 检查残差。静态合格只意味着可以提交。模型端到端耗时和数值执行时间分别计费，生成阶段没有跑完整求解来预知成功。原始文件加载和预先提取特征未纳入请求耗时。
3. 所有两个不同输入的有序对组成受控的独立会话。按一次调度机会回放，假设在给定时刻前通道尚未开放，确认耗时为配置中的 1 毫秒。到开放时刻确认当前选择，未及时到达的方案不能替换原调用。可晚于开放时刻排队启动。服务期限从开放时刻起算。任务执行非抢占，超期和验收失败仍记执行成本。两阶段实验没有实测推理与计算并发干扰，SimGrid 使用通道占用时间，未模拟 MPI、网络或 GPU 内核间竞争。
4. PAI 和 HPC2N 仍保留原始用户与作业边界。每个询问只能重排同一用户的待执行批次，不能改变已提交作业的资源要求或删除依赖。PAI 原配置重排到达时间，使用聚合资源池。HPC2N 用实际节点，原 FIFO 路径完整回放，其他分支只在相同快照试放。四组 PAI 闭环采用规则，模拟时间不含规划器 CPU 和模型时延。不能把这个结果与科学求解合成一个生产收益数字。
5. PED 和 FDS 归档服务于长任务可行性及质量审计。脚本不重复执行整场演算，不给原 Slurm 作业追加授权。需要历史目录和保留的 `datasets/results/slurm.csv`。两类应用都只来自一个账号。

## 环境与复现

- 实验默认复用工作区 `../../../.venv/bin/python`，PAI 与 AccaSim 使用 `~/.cache/szc-pai-venv/bin/python`，可通过 `SCI_PY`、`PAI_PY` 指定。前者实测 Python 3.13、NumPy 2.5.2、SciPy 1.18.1，缓存 `~/.cache/szc-sparse/cupy` 中为 CuPy CUDA 12.x 13.6.0 和 fastrlock 0.8.4。后者依赖见 [requirements.txt](../pai/requirements.txt)。通过 `CUDA_PATH`、`LAB_GPU` 控制实机，默认 CUDA 12.9、卡 3，BLAS 单线程。只启动和回收本批次私有回环端口的 Ollama 服务。不会替换用户常驻模型。
- 数据缓存由 `SZC_DATA_CACHE` 指定，默认 `~/.cache/szc-sparse`。公开矩阵和 ASlib 缓存缺失时通过 curl 下载并验摘要。PAI 源码使用同一工作区的 `clusterdata`，AccaSim 使用现有固定版本缓存。路径覆盖变量为 `PAI_SIM` 和 `ACCASIM`。前置检查会核对两套轨迹摘要。
- SimGrid 3.24 已从本机临时解包目录复制到持久缓存 `~/.cache/szc-simgrid/3.24/usr`。用 `SIMGRID_PREFIX` 指定其他前缀。需要头文件、共享库和 g++。该版本在本机 Ubuntu 20.04 可从 `libsimgrid3.24` 和 `libsimgrid-dev` 解包获得。使用 [构建脚本](build.sh) 每次重新编译。
- 本目录的 [config.json](config.json) 冻结输入、备用规则、重复数与敏感性扫描。窗口和预算为实验控制量。改变时应记录来源，并保留原配置对照。复现受共享主机负载与模型服务状态影响，SHA-256 校验针对输入和既存产物，不要求新计时逐位一致。

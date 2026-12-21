# 面向 Agent 的多租户 HPC 函数服务与在线调度

[完整研究报告](paper/report/README.md) · [17 页 PDF](paper/report/SZC-Agent-HPC.pdf) · [网页阅读版](paper/report/index.html)

[询问范围与派发机会的 2×2 实验](tensor/horizon/README.md) · [交互追踪请求与补充规则](tensor/horizon/evidence/explore.html)

[三类合同下的多租户调度与 2×2 对照](tensor/contract/README.md) · [交互查看试错成本与联合询问](tensor/contract/evidence/explore.html)

[四卡负载变化与 2×2 实验](tensor/drift/README.md) · [交互比较复测与直接尝试](tensor/drift/evidence/explore.html)

[张量缓存与 4090 独立复测](tensor/reuse/README.md) · [交互查看方案过期、执行失败与撤销](tensor/reuse/evidence/explore.html)

[跨函数实验与适用边界](tensor/poisson/README.md) · [交互复盘两家租户如何释放一个窗口](tensor/poisson/evidence/explore.html)

[PAI 与 HPC2N 连续到达实验](tensor/stream/README.md) · [交互查看额度、租户与公平性对照](tensor/stream/evidence/explore.html)

[两阶段协商与提交侧早停实验](tensor/negotiate/README.md) · [比较不同预算下的交付](tensor/negotiate/evidence/explore.html)

[4 至 128 个 Agent 的联合询问实验](tensor/scale/README.md) · [切换队列与查看调换路径](tensor/scale/evidence/explore.html)

[创新性复核](tensor/probe/related.md) · [联合询问与固定菜单对照](tensor/probe/README.md) · [交互检查第 18 组](tensor/probe/evidence/explore.html)

[条件授权和多租户等待实测](tensor/lease/README.md) · [比较实机交付、许可与 17 组队列结果](tensor/lease/evidence/explore.html)

[函数边界调度与双侧协商实测](tensor/guard/README.md) · [比较授权风险与实际时间线](tensor/guard/evidence/explore.html)

[实机交付与资源协商](tensor/README.md) · [切换算例与期限](tensor/evidence/explore.html) · [双 CUDA 流并发结果](tensor/evidence/concurrent.csv)

[先前的稀疏求解与队列实测](live/README.md) · [真实请求审计](live/evidence/requests.csv) · [全队列与角色消融](live/evidence/cluster.csv)

[论文论证链与当前摘要](paper/README.md) · [交互证据图](paper/figure.html) · [方向价值与交付边界核验](paper/audit.json)

[全量实验平台](experiments/README.md) · [动机、创新与证伪路线](experiments/RESEARCH.md) · [小规模联调报告](experiments/evidence/smoke/report.md)

[数据集筛选与实机验证](datasets/README.md) 覆盖 ASlib 工业求解记录、SuiteSparse 跨设备求解、PED 和 FDS 历史验收，以及 Slurm 的实际等待窗口。

[双侧 Agent 实验原型与结果](pai/README.md) 在 AccaSim 的 HPC2N 负载和阿里巴巴 PAI 原版仿真器上，分别检验向谁提问、如何用首份回复调整下一次请求。含 LangGraph、OR-Tools、本地 Qwen 记录及逐节点放置核验。当前计划粒度为同一用户待执行的作业批次。

[v0.2 研究笔记与精确小例](architecture/v0.2.md) 按决策重新界定三项相关工作的重合范围，检验在试算预算相同时，A 的结果能否改变集群向 B 请求的计算路径。

[2026-12-16 设计查重与可行性复核](review_20261216/README.md) 对照 Bursar、Diamond Agent、RLSA 等工作，包含预授权对照和 96 次 CPU 配对求解。[查重前 v0.1 快照](snapshots/szc-agent-hpc-v0.1-20261216.zip) 已保留。

[双侧 Agent 框架与协商协议](architecture/README.md) 定义提交侧、HPC 侧和执行层的职责、消息与回退规则。[交互推演](architecture/walkthrough.html) 可以调整节点容量、询问耗时和证据变化。

[实机测量生成成本、数值成功率和剩余有效期](plan_lab/pilot01/report.md) 在共享 4090 和 CPU 上让本地模型试算、选择或组合迭代求解计划，并与同时执行的直接法比较。配套[实验环境与复跑步骤](plan_lab/README.md)。

[三项协商假设的复核与精确小例](negotiation_review.md) 推导何时值得主动询问、如何选择对象。合成例中，放开询问预算后单轮并行与双轮自适应的准入数相同。

[提交侧与集群侧 Agent 协商的先例](negotiation_prior_art.md) 对照已有资源报价、双向协商和 LLM 选址系统，给出检验多租户条件下协商价值的实验设计。

[Agent 如何决定下一批 HPC 调用](agent_decisions.md) 从 24 次真实 PED 结果出发，讨论计算结果与集群排队如何共同改变后续调用，以及如何检验 Agent 的独立价值。

[Agentix 精读与 SZC 研究定位](agentix_study.md) 梳理了程序级调度、关键路径估计、吞吐对照，以及 HPC 工具侧可检验的研究假设。

> [创新性评审与基线复核](novelty_review.md) 对照了 HPC、工作流与 Agent 服务文献。补齐静态宽度后，R6 在部分高负载点落后。下文的会话感知和多租户机制均为待验证假设。

本目录包含单卡工具调用、FDS 节点重放和 [SimGrid 2×2 会话调度消融](factorial_report.md)。第三项使用合成的两轮会话，已验证部分多租户调度机制。联合策略比单独动态选宽节约槽时，但没有稳定的 P95 优势。真实 Agent 尚未接入调度仿真。

## 研究对象与边界

研究对象是多个项目共享的 HPC 函数服务。项目可同时使用多个 Agent，也可提交传统批作业。函数是注册过的计算程序，允许持续数秒至数天、使用多个进程或同时占用多个节点。Agent 提交计算意图、输入引用和约束，取得调用 ID，异步获取结果或取消请求。函数服务负责选择可用资源模式、执行位置和启动时间，底层资源管理器负责落实分配、隔离和计量。

**核心问题**是当下一轮调用取决于尚未返回的结果时，如何分配有限的节点和租户份额，使更多会话尽早获得有效结果，同时限制突发请求对其他租户和传统批作业的影响。工业接口可参考 [Globus Compute 的函数注册与执行端点](https://www.globus.org/platform/services)，项目级历史用量可参考 [AWS Batch 的份额机制](https://docs.aws.amazon.com/batch/latest/userguide/share-identifiers.html)。是否采用具体平台可独立于调度策略决定。

## 调度器可见的信息

|对象|接口或状态|决策中的用途|
|---|---|---|
|租户|项目 ID、权重、资源上限、历史用量|按项目累计所有 Agent 和批作业的使用量，防止拆分会话增加份额|
|会话|开始时间、可选期限与预算、当前等待哪些结果、继续条件|识别能让 Agent 继续推理的调用，区分等待全部、任一或至少 k 个结果|
|函数调用|函数版本、输入规模、就绪时间、依赖、可取消性|只调度已就绪调用，取消时区分排队中和运行中|
|资源模式|节点数、每节点 CPU/GPU/内存、布局约束、预计时长及误差|固定规格作业有一个模式，可选并行度作业有多个模式，启动后按模式占用|
|集群|每节点可用资源、预计释放时间、已有预约|检查同节点放置或多节点同时分配，计算回填是否影响已承诺作业|

应用适配器将结果转换为已完成、失败或新调用等事件。调度器只使用当时已知的依赖和约束。未提供继续条件的会话按普通调用处理。首轮验证以非抢占 CPU 作业为主，多节点 MPI、GPU 和多资源公平分别需要额外标定。推理使用的 GPU 与受调度的 HPC GPU 作业应分别记账。

### Agent 带来的可检验差异

假设两个同权项目各有八个就绪调用。项目 A 的 Agent 拿到两个有效结果即可决定下一轮，项目 B 需要全部结果才能汇总。如果只看单次调用的截止时间和核数，两组请求可能完全相同。服务知道继续条件后，可以优先完成 A 中最有机会解除等待的两个调用，同时为 B 的长尾任务保留启动机会。其余调用能否取消由应用决定。若 A 后续不再追加任务，预留资源可能浪费。

这个例子用于提出假设。先在相同资源、租户份额和随机样本下比较仅看作业、可见当前工作流、再可见继续条件三种策略。另设能预知未来分支的离线参照，标明所用信息。若改进只来自节点装箱，或普通工作流调度已取得相同结果，就将贡献归入通用 HPC 调度。固定 DAG、动态脚本和真实 Agent 都可触发相似行为，需分别测量。

## 智慧城市数字孪生案例

PED 是行人疏散演算程序，FDS2FOAM 是火灾演算程序。两个程序来自同一智慧城市数字孪生项目，可分别作为多种并行度的短调用与长调用样本。保留各自真实输入、校验规则和运行记录。当前没有证据表明 PED 的输出决定 FDS 的启动，也没有依据把两类程序划给不同租户。混合到达、跨程序依赖和租户归属均须标注来源或明确为合成设定。

例如，在 64 槽节点上，一个 35 槽的长调用会留下 29 槽。此时把合适的短调用放入剩余空间，可保留另一完整节点供后来的宽作业使用。应通过改变作业宽度、节点容量、到达率与可选模式，检验这一效应是否依赖 35/64 这个特例。

## 已跑实验一 · 单卡工具调用

[agent_probe.py](agent_probe.py) 在单张 RTX 4090 上调用本地 Ollama 的 qwen3.5:9B，关闭思考，使用 4096 上下文和温度 0。模型先选择 read_run，脚本读取 [FDS 历史记录](../schedule_plots/fds2foam_schedule.csv) 并回填状态、原因和窗口数，模型再选下一步。第二步只记录意图，未提交、发布或通知任何人。

|记录|返回结果|下一步工具选择|
|---|---|---|
|fds_2_32|120/120，通过|publish_summary|
|fds_4_16|118/120，数值不稳定|request_review|

首次冷启动请求在 90 秒超时。提高超时并限制输出后，已加载模型的四次请求分别为 15.77、0.48、0.32、0.29 秒，详见 [JSONL](agent_probe.jsonl)。样本只覆盖两条显式分支，不足以估计延迟分布或自主规划能力。独立服务已停止。复跑时可指向已加载同名模型的本地 Ollama 服务，在本目录执行以下命令。

```bash
PROBE_URL=http://127.0.0.1:11434 python3 agent_probe.py
```

## 已跑实验二 · 节点边界的影响

[SimGrid](https://simgrid.org/) 3.24 S4U 管理虚拟时钟、节点及作业到达和完成。作业在单节点一次性占用 35 槽，运行至完成。节点槽位由 [placement.cpp](placement.cpp) 记账，时长以 sleep_for 重放，未模拟 MPI、网络、CPU 争用或 Slurm 内部算法。这个约束来自 [实际提交脚本](../fds_2_32/job.sbatch) 的单节点申请。单池仅用于与旧框架对照。

[replay.py](replay.py) 沿用旧框架 480 小时泊松到达、24/48/72 小时期限、五个种子、(2,32) 模式 63021.09 秒及对数正态扰动 σ=0.03。为精确复现，扰动按启动顺序抽取。负载 32× 和 64× 对应每小时 0.8 和 1.6 个作业。统计所有到达，运行至清空队列。表中是种子等权平均，预留率分母为总槽位乘以到达窗口和末作业完成时刻中较大者。预留率不代表硬件忙碌率。

|容量|负载|FCFS 按时率|EDF 按时率|预留率|仿真总时长|
|---|---:|---:|---:|---:|---:|
|1 × 1024|32×|100%|100%|45.61%|496.65 h|
|16 × 64|32×|97.15%|100%|45.40%|499.10 h|
|1 × 1024|64×|88.35%|100%|91.39%|501.50 h|
|16 × 64|64×|10.52%|10.13%|53.76%|852.54 h|

在 64× 单池下，两种策略分别对齐旧 CSV 的 static_2_32 和 cheap。五个种子的按时率、预留率和时长均通过程序核对。该负载的 cheap 始终选择 35 槽，所有任务同宽，跳过队头没有额外作用。[40 行原始结果](placement.csv) 可用于逐种子检查。

单池最大并发为 floor(1024/35) = 29，分节点后为 16 × floor(64/35) = 16。以 17.51 小时估算，最大吞吐约从 1.66 降至 0.91 个/小时。64× 超过后者，换排序规则无法消除积压。该结论仅适用于当前固定模式和单节点限制。若允许跨节点 MPI，必须另测跨节点耗时。

### 在本机复现

本次使用 Ubuntu 20.04 的 libsimgrid3.24 和 libsimgrid-dev（3.24+dfsg-3），下载到临时目录解包。以下命令在本目录执行，需要 g++、Python 和 NumPy。重跑会更新 placement.csv。

```bash
build=$(mktemp -d)
(cd "$build" && apt-get download libsimgrid3.24 libsimgrid-dev)
for pkg in "$build"/*.deb; do dpkg-deb -x "$pkg" "$build/deps"; done
g++ -std=c++17 -O2 -I"$build/deps/usr/include" placement.cpp \
    -L"$build/deps/usr/lib" -Wl,-rpath,"$build/deps/usr/lib" -lsimgrid -o "$build/placement"
python3 -B replay.py "$build/placement"
```

## 跨应用验证方案

先冻结调度规则和超参数，再替换函数、工作流和背景负载。允许各应用按同一方法标定运行时间，记录标定成本。将整类未参与调参的程序和未见过的输入规模留作测试。分别报告每类负载的收益与退化。

|证据及来源|用来回答的问题|使用边界|
|---|---|---|
|智慧城市 PED、FDS 实机记录|有噪声、加速非单调、时长相差很大时如何选模式|属于同一项目的两个应用|
|[NASA NAS Parallel Benchmarks](https://www.nas.nasa.gov/software/npb.html) 的 EP、CG、FT|并行计算、通信和访存特性改变时，模式选择能否迁移|按程序、输入级别和合法并行度分别测量，单机数据不外推跨节点通信|
|[WfCommons WfInstances](https://wfcommons.org/instances) 的多应用执行记录|任务依赖、并行分支和汇合点变化时，工作流策略能否迁移|保留固定 DAG 作对照，另加的条件分支单列为合成负载|
|[Parallel Workloads Archive](https://www.cs.huji.ac.il/labs/parallel/workload/logs.html) 的生产批作业日志|背景负载突发时能否维持租户隔离与批作业服务质量|审查 [SWF 字段](https://www.cs.huji.ac.il/labs/parallel/workload/swf.html)，用提交时间重排，缺失项目 ID 时明确标注用户代理或合成租户|
|4090 上实际采集的多轮工具调用|结果、推理延迟和剩余预算如何改变后续负载|区分真实调用、用历史结果驱动的调用和人工生成的分支|

### 对照实验与判据

|实验|固定项与变化项|主要观测量|
|---|---|---|
|资源模式与放置|固定租户策略，依次加入选模式、节点感知放置和回填|工作吞吐、预留核时、排队时长、总量足够但无法放置的等待时间|
|租户隔离|同一背景负载下单独增加一个项目的突发量或 Agent 数|其他项目的 P95 等待增量、持续有需求时实际份额与目标份额偏差、批作业归一化周转时间|
|会话反馈|固定模式候选、放置和公平策略，改变调度器可见的会话信息|从提交到满足继续条件的等待、会话端到端 P95、有效完成数、未被消费的核时|
|泛化边界|整类留出应用，改变节点规格、并行度、负载和运行时间预测误差|分应用报告相对基线的变化、配对置信区间及最差退化|

无期限会话报告完成时间与单位时间有效完成数。有期限会话另报按时且通过校验的比例，分母包含拒绝、超时和失败的原始请求。只有应用确认的终止条件才算有效完成。区分提前解除 Agent 等待和最终完成，防止仅优化首次反馈。仅在实测或有独立校准模型时报告实际 CPU 秒。

### 实验控制与实现顺序

1. **实机校准。** 本机 32 物理核、64 逻辑 CPU。Slurm 为单节点、sched/backfill、priority/basic、task/none，未登记 GPU GRES。PED 脚本从可见 CPU 列表取前 N 个，混跑前应检查容器实际 CPU 集合互斥，记录 SMT 和 NUMA。先测 PED 单跑与 FDS 共置的时长、CPU 秒、容器启动和校验成功率。[PED 表](../schedule_plots/pedestrian_schedule.csv) 每档仅三次，48 槽时 CPU 秒/墙钟秒约 1.10。用实测档位做主结果，插值另做敏感性分析。FDS 主实验只用六个通过的模式，两个超时和一个数值失败单独建模。
2. **分离两种时钟。** 一张卡采集真实提示、工具参数、推理耗时、输入输出 token、校验结果和后续分支。其余卡按需要做独立副本并发压测。保存每轮可见的状态，仿真到达工具完成事件时才释放下一轮，加入实测推理延迟。若分支依赖等待或剩余预算，应按当前模拟状态重新选择，不能照抄原始绝对时间或预知后续分支。相同请求比较固定调用图和结果驱动的调用图，量化 Agent 带来的额外变化。
3. **集群与负载。** 初始设定为 16、64、256 个 64 槽节点，三个项目按 2∶1∶1 分配份额，轮换相同和不同的应用组合。按各拓扑独立标定的参考容量扫描轻载、临界和过载，同一拓扑的各策略共用到达率。另保留相同绝对到达率的跨拓扑对照。
4. **候选算法。** CPU 实验按项目历史核秒除以目标份额排序。项目内对有期限的会话用剩余期限减去已知必需路径耗时估计紧迫度，对无期限调用引入等待时间权重。在可行模式和节点组合中，评估调用对解除会话等待的作用、占用成本与放置后的碎片。为等待过久的宽作业建立启动预约，允许预计不推迟预约的任务回填。每次到达、结果返回、取消或资源释放时重算。
5. **复现。** 基线包含固定模式 FCFS、有期限时的 EDF、项目公平份额加回填、可见当前依赖的工作流调度。新实验按会话、调用和重试编号绑定随机样本，独立于启动顺序。闭环策略可产生不同的调用数，须同步报告实际工作量与结果质量。只有在真实 Slurm 上运行的策略才称为 Slurm 实测。可用 [Batsim 动态作业注册](https://batsim.readthedocs.io/en/latest/protocol.html) 重放已选定的模式并核对事件顺序。

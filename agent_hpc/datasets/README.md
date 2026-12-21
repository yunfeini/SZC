# 双侧 Agent 调度的数据集筛选与实测

2026-12-16 · [研究设计](../architecture/v0.2.md) · [公开矩阵实测](results/by_case.csv) · [工业 SAT 十折结果](results/aslib_folds.csv) · [本机归档复核](results/summary.json)

**建议优先用 SuiteSparse 做可执行的跨设备实验，用 ASlib 测量固定候选集合留下的改进空间，用 HPC2N 做多用户队列回放。** PED 与 FDS 为智慧城市数字孪生的长任务实例，可以检验计算计划的有效期和验收边界。此次检索没有发现一个数据集能把同一科学输入、不同算法的可验证结果、多租户队列和真实授权回复同时关联起来。各层结论独立，不能按行拼接成生产记录。

## 1. 哪些数据能回答研究问题

|来源|有直接证据的部分|使用限制|
|---|---|---|
|[ASlib](https://www.coseal.net/aslib/) 的 [SAT12-INDU](https://github.com/coseal/aslib_data/tree/551b22beef8df17de59286b4822ef720e0aa4d6f/SAT12-INDU)|同一工业 SAT 实例在多种求解器上的运行时间、状态和统一折划分。下载并检查了完整场景的运行表、标签、折划分和说明。|场景表没有每次运行的资源形状、证明文件、租户队列。用于固定算法集合的强基线。|
|[SuiteSparse](https://sparse.tamu.edu/about) 与 [Ginkgo](https://github.com/ginkgo-project/ginkgo-data)|选取 HB/sherman1–5 与 [Schmid/thermal1](https://sparse.tamu.edu/Schmid/thermal1)，全部 MAT 文件有原始 A、b。对照检查相同矩阵的 V100 与 Xeon 各 6 份 JSON。|12 份 Ginkgo 样本均有稀疏矩阵向量乘法记录，均未给出 solver 结果。整次求解须另外计时。这一判断仅针对抽查文件。|
|[AccaSim 的 HPC2N](https://accasim.readthedocs.io/en/latest/examples.html) 与 [Alibaba PAI](https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2020/simulator)|[已有实验](../pai/README.md)中，HPC2N 回放 200,734 条、保留 41 份资源冲突快照。PAI 抽取 20,000 个作业、245 个用户。|公开作业没有等价算法标注。PAI 官方仿真器重排到达时间。不能假定某个历史作业可以换成矩阵求解或 PED。|
|[WfCommons](https://docs.wfcommons.org/en/latest/analyzing_instances.html)、[Frontier 遥测](https://doi.ccs.ornl.gov/dataset/2cfa2292-3f9d-549c-b2d2-c9aff1557218)、[OpenML Runs](https://docs.openml.org/concepts/runs/)|分别适合研究工作流依赖、作业级资源行为和同一机器学习任务的多种方法。|本次仅检查发布说明。没有从说明中确认可关联的跨租户协商、替代计划与独立验收记录。|

## 2. 预先选好求解器能做到什么程度

[下载清单](results/aslib_sources.json) · [统计](results/aslib_summary.json) · [逐折结果](results/aslib_folds.csv)

核对 1,167 个实例 × 31 个求解器共 36,177 条记录，每个组合仅 1 次。按发布的十折划分，每折只用训练部分选出成功覆盖最多的单个求解器和覆盖并集最大的二元组合，平手按名称排序。测试部分只按原表 `ok` 计算，所有实例恰好测试一次。

|策略|覆盖实例|占全部实例|
|---|---:|---:|
|训练折固定一个求解器|859|73.6%|
|训练折固定两个，任一成功即算覆盖|904|77.5%|
|事后查看全部 31 个，任一成功即算覆盖|958|82.1%|

固定双候选比单候选新增覆盖 56 个、丢失 11 个，净增 45 个。全量数据上事后挑出的最优固定二元组合覆盖 907 个。939 个实例至少有两条成功记录，209 个实例没有成功记录。

**对十折双候选基线，最多还有 54 个实例可以通过换算法增加覆盖，占全部的 4.63 个百分点。** 这个上限限于这 31 个求解器、原始运行记录和各自 1,200 秒的截断条件。双候选按并集统计，实际尝试两次可能耗费双份预算。904 和 958 都不能直接当作在线系统成功数。已覆盖的 904 个实例中有 819 个在组合之外存在耗时更短的成功记录，未扣除选择、并发和试错成本。

[数据说明](https://raw.githubusercontent.com/coseal/aslib_data/551b22beef8df17de59286b4822ef720e0aa4d6f/SAT12-INDU/readme.txt)将超时、内存耗尽与崩溃合并。标签表中有 998 个已知 SAT/UNSAT 标签，和有求解器成功的实例数不同。这里没有独立检查 SAT 赋值或 UNSAT 证明，也没有用标签预测运行结果。

## 3. 同一个输入能否跨 CPU / GPU 执行并独立检查

[数据源与 SHA-256](results/sources.json) · [环境](results/device.json) · [54 次原始记录](results/solves.csv)

直接读取原始 Problem.A 和 Problem.b，FP64，三个算法各重复三次。CPU 使用单线程 BLAS，GPU 使用本机一张 RTX 4090。保留原始矩阵与右端项，在求解器之外调用[项目检验函数](../plan_lab/solvers.py)，要求相对残差 ‖Ax−b‖₂/‖b‖₂ 有限且不超过 10⁻⁷，并检查已提供的返回码。

|路径|通过次数|thermal1 中位耗时|
|---|---:|---:|
|CPU SuperLU|18/18|1.40 秒|
|CPU ILU 预条件 + BiCGSTAB|15/18|12.24 秒|
|4090 稀疏 QR|18/18|3.80 秒|

[CuPy lsqr](https://docs.cupy.dev/en/v13.4.0/reference/generated/cupyx.scipy.sparse.linalg.lsqr.html) 在本机 13.6.0 版调用 cuSOLVER 的 dcsrlsvqr，返回的迭代状态为空。记录包含构造求解器、数据传输及首次初始化，不含文件读取和事后验证。机器共享、执行顺序固定，样本少，不能据此推广硬件性能排序。

HB/sherman2 的迭代路径三次均到达 10,800 次迭代上限，残差约 0.126，另两条路径全部通过。残差小只能说明满足指定方程检验，对 [HB/sherman3](https://sparse.tamu.edu/HB/sherman3) 这类病态问题尤其要留意解误差。没有使用参考真解。六个输入中单独使用 CPU LU 已全部通过，其中五个的中位耗时在 2–41 毫秒左右。结合[先前不同请求的 Qwen 时间记录](../pai/README.md)，对短任务必须加入直接调用、缓存和固定菜单对照。这里未调用模型生成计划。

## 4. 智慧城市场景能支持哪些结论

本轮重新检查历史输入与输出，并重建 FDS 网格划分，没有重跑完整行人疏散和火灾演算。两类任务各只有一个原始场景，所有 Slurm 记录属于同一账号。

**[PED 行人疏散](results/ped.csv)**。8 档核数，SC_Test、1,000 人、baseline、30 fps。对 24 个保留结果重新运行[项目验收器](../../pedestrian-sc-test-slurm-20261109/entrypoint.py)，均通过，耗时 534–775 秒。Slurm #64 另有一次 4 核运行超过 3,600 秒，只有日志。按实际启动计为 24/25，排除了 20 人测试及启动前失败。各次总疏散时间为 187.84–203.58 模拟秒。原始设置和完成状态一致仍不足以证明统计等价，需进一步控制随机性与重复数。

**[FDS 与 OpenFOAM 耦合演算](results/fds.csv)**。13 个 Slurm 作业中有 9 份最终配置归档，4 次早期失败仍保留在账本中。逐份核验相同的 1,895 个输入文件和 2,433,024 个单元，按作业脚本重建 9 个分区输入，全部与历史文件逐字节相同。32 秩采用 `2,8,2` 轴划分。重建字符串中位耗时约 6.5 毫秒，未计准备、模型、验证和模拟时间。

9 份最终配置有 6 份满足原有稳定性、CFL、源项激活、参与程序状态、120 个耦合窗口及终点 600 秒等条件，耗时 17.51–53.75 小时。[既有失败分析](../../schedule_plots/fds2foam_schedule.csv)记录两次超时、一次数值不稳定。**6/9 是配置验收数，按作业计为 6/13。** 对通过的 6 份热释放率序列，按各自采样时间做梯形积分，以极差除以最小值计算，积分相差 1.42%，峰值相差 17.00%。这些是观测差异，未设定应用容差，无法认定 6 个结果都可以互换。每个配置仅一份最终记录，也无法归因于核数。

**[真实的等待窗口](results/slurm.csv)**。PED #66 的提交时间为 2026-12-01 15:14:08，[串行脚本](../../srun_batch_pedestrian.sh)使用 afterany。以 Slurm Eligible 为准，18:22:57 才可调度，22:47:58 启动，等待 15,901 秒。期间同节点的 FDS #51、53、55、56 合计占用 55 个 CPU。按本次查询的 E11 配置 64 个 CPU 估算，可用 9 个。#66 要求 16 个，前一批 #65 实测用 8 个 CPU、2,098 秒完成三次运行。单看 CPU 和时长，8 核批次能放入这段空档。原始目的是按核数测量性能，没有变更 #66 的授权。此处未重建历史预留、内存和调度策略，不能将等待时间算作实际节省。

## 5. 双侧 Agent 的实验判断

1. **可以开展的实验**。用 SuiteSparse 实测同一输入的跨设备替代和验证失败，ASlib 测固定算法集合的覆盖上限。用 HPC2N 单独验证实际资源冲突和放置。PED 可用于固定核数清单的对照。FDS 可检验应用侧能否拒绝数值不合格的计划。
2. **目前缺失的关键证据**。这些数据没有同时记录租户 A 的真实回复、租户 B 获准搜索的新计算路径以及有效期。仅仅按空闲 CPU 改核数，或者在已知清单中换求解器，既有调度器也能处理。不能据此宣称双侧协商有收益。
3. **下一轮最小实验**。保留两份独立授权的真实提交，记录集群首次观察、A 回答、向 B 发问、B 生成和验收完成、资源状态变化、提交结果与成本。用同一快照和相同搜索预算做 2×2 对照，分别开关“使用 A 的回复定向询问 B”和“允许 B 现场构造计划”。固定清单组也可按最新资源重新组合。只统计验收通过且过期前能放置的结果，扣除推理、试算与等待成本，另外报告对其他租户的影响。用不同输入划分训练与测试，重复运行不作为独立任务。若增量只来自预先可枚举的选择，应将贡献限定为资源感知的算法选择。

## 复核

在本目录执行，结果输出到新目录。ASlib 脚本仅需 Python 标准库和 curl。矩阵脚本使用工作区虚拟环境，GPU 扩展位于独立缓存。源文件按清单校验。仅复核归档时，可直接将 results 中的 solves.csv、sources.json 和 device.json 复制到新目录，跳过 GPU 运行。

```bash
out=$(mktemp -d)
py=../../../.venv/bin/python
"$py" -B aslib.py "$out"
# 本机已装好下列缓存依赖，新环境按需执行
# uv pip install -p "$py" --target "$HOME/.cache/szc-sparse/cupy" --no-deps cupy-cuda12x==13.6.0 fastrlock==0.8.4
CUDA_VISIBLE_DEVICES=3 ./run_public.sh "$out"
ARCHIVED_SLURM=1 OPENBLAS_NUM_THREADS=1 "$py" -B local_cases.py "$out"
"$py" -B summarize.py "$out"
```

本地复核依赖 SZC 原始目录。取消 ARCHIVED_SLURM 可从本机 sacct 重新读取作业。历史 CPU 数取本次 scontrol 查询值。已从缓存和账本重新提取过一次，输入清单、十折结果、PED 数据及 FDS 非计时字段一致。

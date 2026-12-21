# 双侧 Agent 计划询问的创新性复核

2026-12-16　[本轮实验](README.md) · [可交互反例](evidence/explore.html) · [原论文论证链](../../paper/README.md)

**结论**　双侧 Agent、条件授权、按需调用模型、提前准备和限制排队损失都有直接近邻。适合作为研究问题的是，在一次申请可能改变多个任务的可用位置、计划需要试算且版本会失效时，集群应当为哪个应用的哪一种资源条件付费。这个问题具有系统研究价值。现阶段还没有证据表明提出的联合选择算法具有独立于现有方法的显著优势。

## 直接重合与尚待证明的区别

| 主张 | 相关工作已经覆盖的决策 | 对 SZC 的要求 |
|---|---|---|
| 用户与集群各有一个会协商的 Agent | [AgentTax，2026-12-14 预印本，§5 与图 16](https://arxiv.org/pdf/2612.22614#page=11) 基于生产集群测量，提出调度侧依据历史运行与策略向用户侧给出资源选项，允许还价并由控制器落实。[RAMP](https://arxiv.org/abs/1512.04343) 更早研究多代理 HPC 资源交易。 | AgentTax 把该机制列为设计构想。它对角色与交互已有直接覆盖。保留双侧接口，贡献必须落到付费产生的选项如何改变其他会话的排程。 |
| 集群 Agent 主动探测和筛选 | [Hierarchical Server Architecture for Agentic Science，预印本](https://arxiv.org/abs/2608.05332) 实现跨提供方的动态资源发现、异步协商与选择。 | 区分选择已有提供方和请求应用生成尚未验证的执行图。只有新图不可被廉价枚举时，后一项才有说服力。 |
| 选择何时调用昂贵模型 | [RLSA，SC26 WORKS 工作坊摘要](https://sc26.supercomputing.org/proceedings/workshops/workshop_pages/ws_worksp128.html) 已经通过下游排程收益在大模型报价与快速代理间选择，考虑工期、均衡和推理费用。 | 不能以减少 LLM 次数为主要创新。给规则规划器同等信息和预算，再比较它无法产生的动作。 |
| 利用程序上下文和预测提前准备 | [Agentix，NSDI 2026](https://www.usenix.org/conference/nsdi26/presentation/luo) 根据程序进度排列和抢占模型调用。[Presage，预印本](https://arxiv.org/abs/2611.36851) 结合服务状态选择配置并预测后续阶段。[Scaling Proactive Compute，预印本](https://arxiv.org/abs/2612.00191) 研究任务到达前的主动计算。 | 程序上下文、提前思考与未来机会均有先例。论文需展示前一次回答怎样使另一个租户的计划有价值。 |
| 复用授权和预测性预取 | [Cooperative Secondary Authorization Recycling，HPDC 2007](https://people.ece.ubc.ca/qiangw/publications/hpdc07-paper.pdf) 缓存并共享授权决定，处理策略变化。[Prefetching and Caching for Minimizing Service Costs](https://guocongquan.github.io/publications/journal/PerfEva-2020-prefetching.pdf) 研究何时预取比等待请求更经济。 | 权限复用属于已有机制。在相同版本寿命与准备费用下，比较预装菜单、普通缓存、按频率预取与按全队列交付价值询问。安全授权与科学计算许可语义不同，复用机制相近。 |
| 资源变化驱动重新规划 | [CLARINET，OSDI 2016](https://www.usenix.org/conference/osdi16/technical-sessions/presentation/viswanathan) 联合考虑查询计划和任务调度。[QOOP，OSDI 2018](https://www.usenix.org/conference/osdi18/presentation/mahajan) 运行时重规划。[TetriSched，EuroSys 2016](https://www.pdl.cmu.edu/PDL-FTP/CloudComputing/tetrisched-tumanov-eurosys16.pdf) 将未来可用资源纳入时空排程。 | 给中心优化器已登记选项和相同的可见窗口。要研究的是获得新选项的代价、耗时与可复用范围。 |
| 花有限预算探索不确定性 | [Scheduling with a Limited Testing Budget，ESA 2023](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.ESA.2023.38) 研究付费测试来缩短任务处理时间。[Pandora’s Box Problem With Time Constraints](https://arxiv.org/abs/2407.15261) 纳入检查用时、随时间变化的费用及收益衰减。 | 付费查询和过期本身已有理论模型，必须明确本系统一次检查究竟改变了多少个可能的排程。 |
| 以少量询问提高整体匹配 | [Blum 等，Operations Research](https://jpdickerson.com/pubs/blum20ignorance.pdf) 研究有限询问下的自适应和非自适应随机匹配。[加权随机匹配](https://arxiv.org/abs/1710.10592) 考虑未知边是否存在。[机器激活成本调度](https://people.iiis.tsinghua.edu.cn/~jianli/paper/soda10.pdf) 考虑付一次资源启用费后可用于多项任务。 | 这是最强的算法近邻。这里一次试算能让同版本的多个请求获得多条相关可行边。不能把经典增广路、固定启用费或穷举两次询问称为新算法。需进一步比较成组询问和受限预取。 |
| 保护其他用户 | [带启动保证的回填](https://faculty.knox.edu/dbunde/pubs/backfillVars.pdf)、[Themis，NSDI 2020](https://www.usenix.org/conference/nsdi20/presentation/mahajan) 与 [HyDRA，2026 预印本](https://arxiv.org/abs/2610.32027) 分别研究作业启动、完成时间公平和排队上界。 | 本轮只测试给定剩余窗口中的可行性，不能声称已经给出生产队列等待保证。 |

这是截至上述日期对公开论文、预印本和会议摘要的定向核查。检索覆盖 HPC agent negotiation、adaptive LLM gating、authorization recycling、prefetching、scheduling with testing、stochastic matching、machine activation 和 bounded backfilling。各链接用于核对具体重叠，未做系统综述或首创性证明。RLSA 的比较限于公开工作坊摘要。

## 哪一部分可以化为已有优化问题

假设每个租户仅有一个请求，预测的候选可用窗口已知，每家最多发一次请求，询问等价且预算为 K。给原有任务到窗口的边标成本 0，给需要新计划的边标成本 1。在匹配中每个任务最多用一条边，选中的成本 1 边可以各自转成一份能覆盖该窗口的询问。反之，任一采用 K 份询问的可行分配最多使用 K 条这类边。于是对每个目标交付数求最小费用匹配，选费用不超过 K 的最大交付数即可。该等价针对预测图与单位询问预算，不包含结果未知、不同试算用时、收到回复后重规划和本文的进一步破同分规则。

若一个租户有三次调用，验证同一份计划一次即可服务三次，逐边收费会重复计算。可用变量 y 表示是否请求某个租户的某档计划，x 表示具体任务是否分到某窗口。限制每个任务、每个窗口至多匹配一次，每家至多选一档，询问总数不超过 K。对原本不可用的边，要求 x 不大于能产生该边的同租户 y 之和。实际执行还必须在获得计划并独立验收后重新匹配。这给出了可以复现的集中式对照，不能把这种整数规划形式单独列为创新点。

## 哪个证据能够改变判断

当前测得 37 份非空回复全部可以在十项确定性菜单中生成。直接预装可覆盖观察到的路径。若同一版本长期稳定，节省重复提问也是合理的基线收益。后续只有同时观察到下列证据，才值得主张一种新的跨租户协商机制。

1. 真实输入变化或版本更新导致预装全部候选的验证费用不可忽略，测出这一费用及实际复用次数。
2. 在事先限定的询问和计算预算内，利用一个应用的回复改变对另一个应用的查询条件，显著超过同预算的确定性重规划、可提前停止的贪心和预取。
3. 收益能在未参与选择的应用、独立时段和真实多租户排队中保留，并满足相同的尾部风险限制。若只有少数互补案例成立，应以机制边界与测量结果为主，避免承诺普遍调度增益。

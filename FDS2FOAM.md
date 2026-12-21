# FDS2FOAM 部署与提交

流程：上传 Docker 镜像包 → `docker load` → `sbatch` 提交 → `srun` 启动 Docker → 保存结果。

服务器需为 Linux x86_64，安装 Slurm、Docker；作业用户有 Docker 使用权限。
交付目录应能被计算节点访问，输出磁盘需有 20GB 以上可用空间。
Docker 镜像提供运行环境，交付目录的 `input/` 已包含完整案例和配置。
默认模拟 600 秒，使用 OpenFOAM 1 rank + FDS 16 ranks。

## 1. 上传

在交付目录的上一级执行，将 `user@server` 替换为实际用户名和服务器地址：

```bash
scp -r fds2foam-longrun-20261104 user@server:~/
```

需上传整个目录，包括 `input/` 中的全部文件。

交付目录：

```text
fds2foam-longrun-20261104/
├── fds2foam-t1-600s-20261104.tar.gz
├── job.sbatch
├── README.md
├── input/                        # 完整案例数据与配置
├── output/
└── logs/
```

## 2. 加载镜像

管理员在实际运行作业的计算节点执行；如果任务可能分配到多个节点，需在这些节点分别加载：

```bash
cd /实际路径/fds2foam-longrun-20261104
docker load -i fds2foam-t1-600s-20261104.tar.gz
```

镜像名称为 `fds2foam:t1-600s-20261104`。

## 3. 准备目录

在提交目录执行：

```bash
mkdir -p logs output
```

`input/` 已有完整输入，不要清空或重命名其中的目录：

```text
input/
├── config/default_params.yaml    # 案例运行配置
├── config/dual_envelope_resolution.t1_f10f16.yaml  # 包络配置
├── config/evidence/              # 拓扑校验配置
├── runs/                         # 两侧算例、网格、气象数据、耦合配置
└── input_checksums.json          # 输入完整性校验清单
```

`output/` 保存结果，`logs/` 保存 Slurm 日志。
案例配置中的 `/input`、`/output` 是容器挂载点；`/opt/fds2foam`、`/usr` 是镜像内的程序位置，不依赖开发机目录。
管理员需保证 `output/` 可由容器用户 UID 1000 写入，例如：

```bash
sudo chown 1000:1000 output
```

## 4. 确认 job.sbatch

模板申请单节点、22 CPU、32G 内存、36 小时，无 GPU。资源需求只在 `#SBATCH` 中填写。
Docker 的 CPU、内存限制读取 Slurm 分配值，CPU 绑定到本次作业分配的核。

三个算法环境变量在模板中定义：

```bash
export ALGO_INPUT_DIR="${SLURM_SUBMIT_DIR}/input"
export ALGO_OUTPUT_DIR="${SLURM_SUBMIT_DIR}/output"
export ALGO_CONFIG='{"openfoam_ranks":1,"fds_ranks":16}'
```

`SLURM_SUBMIT_DIR`、`SLURM_CPUS_PER_TASK`、`SLURM_MEM_PER_NODE` 由 Slurm 自动设置。

| ALGO_CONFIG 字段 | 含义 |
|---|---|
| `openfoam_ranks` | OpenFOAM MPI 进程数 |
| `fds_ranks` | FDS MPI 进程数 |

两侧 ranks 总数不得超过申请的 CPU 数；其余参数读取 `input/config/default_params.yaml`。
通过 `ALGO_CONFIG` 覆盖运行参数时无需修改输入文件；直接修改输入文件需同步更新 `input_checksums.json`。
如平台要求 `partition`、`account`，由管理员补入 `#SBATCH`。
并发任务或再次运行时，为每个任务设置独立的输入、输出目录。

## 5. 提交

在登录节点的交付目录执行：

```bash
sbatch job.sbatch
```

记录返回的作业编号。Slurm 分配资源后，`srun` 启动 Docker，容器内部启动两侧 MPI 进程。
提交成功后可以断开 SSH。

查看排队和运行状态：

```bash
squeue -u "$USER"
```

## 6. 查看结果

Slurm 日志为 `logs/作业编号.out`、`logs/作业编号.err`。
运行结束后查看报告：

```bash
cat output/results/acceptance_run/report.md
```

成功时显示 `status: passed`、`issues: 0`，双方求解器退出码均为 `0`。

| 文件或目录 | 内容 |
|---|---|
| `output/run.log` | 流程日志 |
| `output/results/acceptance_run/manifest.json` | 状态、退出码和校验记录 |
| `output/results/acceptance_run/logs/` | 求解器详细日志 |
| `output/results/acceptance_run/` | FDS 结果及 OpenFOAM 的 `sandbox/openfoam/` 结果 |

退出码：`0` 成功，`75` 输入目录暂不可用，其他非零码表示失败。

镜像的 Docker 短跑已通过；当前 Slurm 启动模板及完整 600 秒结束状态尚待平台验收。

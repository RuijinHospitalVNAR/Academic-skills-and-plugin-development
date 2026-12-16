---
name: remote-compute
description: >
  远端服务器计算任务与本机后台长任务的**执行层**规范：连接档案 → 传输 → 冒烟 → 派单 → 判活 → 判完成 →
  回传验收 → 清理/让路，外加症状→根因→处置的排错索引与 Agent 行为自律。Use when 用户要在远端 GPU 服务器
  或本机后台启动、监控、回传、排查长任务（结构预测 AF3/Mol-1/OpenDDE、MD 模拟、批量推理），或任务出现
  "启动了没结果 / 进程消失 / 疑似跑在 CPU / 退出码 0 但无产物 / 回传半截 / 包里缺文件 / cache 拒登 /
  清理误杀别的批次 / 会话被杀"等症状，或问"远端怎么跑、
  怎么确认跑完了、ssh 断了怎么办、放量前要做什么、回传要带哪些文件"。关键词：远端、远程、服务器、主机、后台任务、
  长任务、必需产物清单、
  nohup、setsid、systemd-run、tmux、ssh、GPU、派单、放量、冒烟、判活、判完成、三验、对账、回传、收包、回传验收、
  watchdog、keepalive、让路、remote、background job、long-running job、GPU job、dispatch、verify completion、
  transfer。边界：引擎特定参数与科学判据走 structure-prediction-analysis / md-simulation-workflow；作业排期、
  缓存复用、打标走 protein-design-workflow；一次性环境部署见 structure-prediction-analysis §2.5（本技能只引用）。
---

# 远端与后台长任务执行 (Remote & Background Compute)

> 定位：只管**执行层**——把任务安全地发出去、确认它真的在跑、确认它真的跑完、把结果完整拿回来、干净地清理与让路。
> 引擎参数、输入格式、科学判据不在本技能。
>
> 素材：约 20 份项目 handoff 的实踩记录（2026-09 → 2026-12），每条标注出处「项目 handoff:行号」与复现次数；
> 完整排错索引见 [references/troubleshooting.md](references/troubleshooting.md)。未实证项标 ⚠️。
> v0.9.26 复核（2026-12-12，用户独立复测 + 本地复现）的结论已并入 §1–§3 与 `scripts/`。

## 0. 何时使用 / 不使用

- 使用：在远端服务器或本机后台启动 / 续跑 GPU 长任务；跨会话确认"上一轮启动的任务怎么样了"；放量前的冒烟与
  三验；回传结果并验收；排查"进程消失 / 疑似 CPU 回退 / 退出码 0 假成功 / 回传半截 / 会话自杀"等执行层故障；
  多项目共用一台服务器时的隔离与让路
- 不使用（转交其他技能）：
  - 引擎启动参数、输入 JSON、MSA 语义、GPU 注入到容器的引擎特定坑 → `structure-prediction-analysis`（§2.3–2.5）
  - MD 协议、力场、收敛判据 → `md-simulation-workflow`
  - 排期、缓存复用、阈值打标 → `protein-design-workflow`（schedule / cache / label）
  - 一次性环境部署（glibc / 驱动 / 镜像构建）→ `structure-prediction-analysis` §2.5，本技能只引用结论

## 1. 核心流程（30 秒版）

```text
S0 档案 → S1 传输 → S2 冒烟 → S3 派单 → S4 判活 → S5 判完成 → S6 回传验收 → S7 清理 / 让路
```

**八条铁律**（每条都反复踩过；括号内为出处与复现次数，详见排错索引）：

1. **不凭发射动作宣布完成**——"已启动 / 已部署"必须三验：进程 + 产物 + 日志尾部（GLP1R:560-564 宣布未验证实为零进度）
2. **判完成看产物实数，且按派发清单逐项核对**——退出码、文件存在性、目录计数、两类文件总数相等都不作依据；
   以终结标记 + 清单内每个（引擎 × 协议 × 作业 × seed）的必需产物为准（"2380 done" 实为 608，TNFR1:397；
   退出码 0 假成功 2 次，Mol-1:505；计数相等只配对 1/2，v0.9.26 复核）
3. **禁止裸 `nohup &`，启动后证明它在 GPU 上**——会话作用域 / 沙箱会无声收割后台进程（4 次以上，
   TNFR1:285）；沙箱后台通道会丢 GPU、torch 静默回退 CPU（gpcr:701）。拉起用 `setsid` / `systemd-run --user`；
   30 s 只是**首次巡检**时间——冷启动 3–4 min 内 `nvidia-smi` 查不到 PID 不算失败，按冒烟测得的冷启动窗口判异常
4. **判活与清理不用 `pgrep -f` / `pkill -f`，也不按名字前缀批量杀容器**——自匹配 = 守候脚本永不触发 / 会话自杀
   （4–5 次以上，ignar:861）；按 PID 文件、`/proc/*/exe`、`nvidia-smi`；容器只按派单时登记的 ID 逐个停
5. **放量前 1 job 冒烟，按必需产物清单验收**——真实尺寸 + 先验证 `cuda.is_available()`（348 job 全灭，GLP1R:610-612）；
   冒烟 job 必须产出本批**全部必需产物**（做 ipSAE 就必须带出配对的 full_data PAE），差一样不放量——
   运行端没带 PAE 开关时事后无法补算，只能整批重跑
6. **总量验收禁令**——`find | wc -l` 出数 ≠ 在跑 ≠ 跑完，两类文件计数相等 ≠ 配对正确：E1 矩阵对账（应跑 × 实跑）+
   E2 归属核验（邻项目 3,575 cif 被算进来，GLP1R:716-720；三犯）；最终以 `requests.jsonl` / `evaluation.jsonl`
   逐项匹配（§2.4、§2.6）
7. **回传收包必校验**——归档完整性测试 + **逐项 SHA-256 清单** + **清单 ↔ 哈希清单 ↔ 解包产物三方核对**都通过才
   确认回传；`tar | zstd` 管道退出码为 0、`zstd -t` 通过都不代表包里文件齐（v0.9.26 复核），文件在清单里但缺哈希记录
   `sha256sum -c` 也查不出（v0.9.27 复核）；软链在**源端**按实体入包 / 悬空即报错，收包产物里出现软链拒收
   （半截残留误判，TNFR1:463）
8. **跨会话以远端实测为准，让路必须有回执**——不信本地记忆（另一会话已装好、本会话重传 2.39 GB，
   GLP1R:593）；无回执 = 未移交（348 job 滞留两天，GLP1R:614-616）；状态快照保鲜期 ≤ 1 巡检周期

关键默认值表（实证出处）：

| 项 | 默认值 / 口径 | 出处 |
|---|---|---|
| 连接 | 专用部署密钥 + 非标准端口 + `IdentitiesOnly=yes`；连接失败 ≠ 主机重置 | GLP1R:544-547 |
| 上 GPU 首次巡检 | 启动后 30 s 查 `nvidia-smi --query-compute-apps=pid,used_memory`；没见到按冒烟冷启动窗口（3–4 min）判异常 | Mol-1 / gpcr / TNFR1（2026-09-17）；RFD4:604 |
| 进程拉起 | `setsid` 独立语句 或 `systemd-run --user --collect`；禁裸 `nohup &`；跨最后一次登出需 `Linger=yes` | TNFR1:285（第四次）；RFD4:1379 |
| GPU 归属 | 调度器 ⚠️ 由调度器分配；裸机派单前锁本批 GPU UUID；容器按 UUID 注入 | HER3:44；gpcr:5；v0.9.26 复核 |
| 启动前三步核对 | handoff 尾部 + 全机 `nvidia-smi` + `systemctl --user list-units` | RFD4:1464 |
| 放量前冒烟 | 1 job，真实尺寸，**必需产物清单**齐（§2.2）后才推全量 | GLP1R:662；v0.9.26 复核 |
| 两次 launch 间隔 | 等前一批占上显存（≥3 min）或合并为一次 | HER3:44 |
| 判完成 | 逐作业产物实数 + 配对齐全 + 终结标记（`.out` STOP/Final、ALL_DONE）+ 按 `requests.jsonl` 逐项核对 | TNFR1:397；MD:396-409；v0.9.26 复核 |
| 对账工具 | 一律 `find`（glob 层级笔误三犯） | GLP1R:745 |
| 总量验收 | E1 矩阵对账 + E2 归属核验 + `accept_check.py` 逐项匹配（含**结构实际解析、PAE 维度 vs 结构 token 数、结果唯一认领**） | GLP1R:716-720；v0.9.26/27 复核 |
| keepalive / watchdog | crontab `*/5` + `@reboot`；停滞阈值按冷启动校准；只处理本批登记的容器 ID，停止走 `docker stop` | TNFR1:403-405,419 |
| 通道重试 | 失败风暴后静置 ≥60 s 再单发 | ignar:760 |
| 回传打包 / 校验 | `pack_results.sh <need>`（summary / struct / ipsae 三档，`tar -h` 落实体软链）+ `zstd -3 -T0`（3.48×）；`recv_check.sh`：`.part` → `zstd -t` → 逐项 SHA-256 → 三方核对 | vnar-feature:1699；TNFR1:415；v0.9.26/27 复核 |
| 清理 | 验收**全绿**（含结构与 PAE 可用性、无归属冲突）才清远端原件；只按派单登记的容器 ID / unit / PID，`docker stop -t` 优先 | TNFR1:401,431；v0.9.26/27 复核 |

## 2. 详细操作

### 2.0 连接与环境档案

每台主机维护一份**档案**（放项目 handoff，不放公开库）：系统与 glibc、驱动 / CUDA、容器运行时与镜像 digest、
GPU 型号与 UUID、conda 环境与可执行路径、挂载点、出网策略、端口与密钥（公开文档一律用 `<REMOTE_HOST>` /
`<REMOTE_PORT>` / `<DEPLOY_KEY_PATH>` / `<CONTAINER_PREFIX>` / `<JOB_PREFIX>` 占位）。

```bash
ssh -i <DEPLOY_KEY_PATH> -p <REMOTE_PORT> -o IdentitiesOnly=yes <USER>@<REMOTE_HOST>
nvidia-smi -L                      # 卡与 UUID：枚举会波动、UUID 会轮转，绑卡一律按 UUID
systemctl --user list-units        # 本机历史 unit（启动前三步核对之一）
```

- **连接问题 ≠ 部署问题**：publickey 拒绝与超时交替，是密钥 / 端口不对，不是主机重置（误判一次空转两天）
- **主机差异逐机探测**：覆盖各数据盘 + `/opt` + 各用户 home + conda env，`sudo -u <owner>` 实测 import；
  `find` 超时 ≠ 不存在（"某机没装"误报）；各机 GPU 注入方式不同，wrapper 逐机固化、禁止照搬
- **坏卡拖垮 NVML**：一张坏卡会让 `nvidia-smi` 整体报错——wrapper 硬拦该卡、survey 排除
- **出网策略不同 → 同批输入不一致**：有的机器能在线检索、有的不通，会让同批结果不可比——批次显式统一 MSA 条件
  （全部关闭在线检索，或全部给 a3m）
- **权重 / 镜像版本先核 md5**：同组比较必须同机同版本成批，不跨版本混表
- **时钟**：远端时钟偏慢 20–25 min 时 `tar` 会刷 future timestamp 警告，无害
- **多项目共存**：独占目录 + 容器名前缀 + 文件名避开他人前缀 + watchdog 只认自家前缀；任务名全局唯一含池序号
  （structure-prediction-analysis §2.5b）

### 2.1 传输（上传）

```bash
tar -czf inputs.tgz -C <local_dir> . && md5sum inputs.tgz
scp -i <DEPLOY_KEY_PATH> -P <REMOTE_PORT> inputs.tgz <USER>@<REMOTE_HOST>:<remote_dir>/
ssh -i <DEPLOY_KEY_PATH> -p <REMOTE_PORT> <USER>@<REMOTE_HOST> 'cd <remote_dir> && md5sum inputs.tgz'
# 两端 md5 一致再解包；链路极差：split -b 256k 分块逐个上传 → 远端 cat 合并 → 整体 md5
```

- **大文件别从本机直传**：本机 → 远端中转只有 KB/s；在构建节点拉取 / 构建，再内网 rsync 或 docker push 下发
- **仅文本通道**（二进制会被损坏成 0 字节）：`gzip | base64`，>3 MB 分块
- **MSA 路径跨环境必须重写**：引擎发现任一链 MSA 路径不存在会**静默推翻全部已给路径重搜**——同路径挂载或改写成
  容器内路径，并给空 MSA 链 query-only a3m（2 次，三台机器卡死在线检索）
- **输入目录禁混非 job 文件**（如 map.json 会被扫成任务）；软链不算文件，跨机用 rsync 不用 `ln`
- **改过的文件全新上传**：`rsync --append` 只对未改动文件安全
- 干跑要覆盖到**落盘那一步**（文件类型 + 数量 + 可解析），只验分片数量不够

### 2.2 冒烟与放量

0. **派单前先定「必需产物清单」**——按引擎、协议和下游用途决定每份 summary 必须配齐什么，冒烟与回传按同一份清单核对：

   | 清单 | 每份 summary 必须配齐 | 适用 | `pack_results.sh <need>` |
   |---|---|---|---|
   | 精简 | 只收 summary | 只做 ipTM 汇总 | `summary` |
   | 结构 | + 同样本编号的 cif | 几何门（接触 / 埋藏面积）、MD、对接等结构下游 | `struct` |
   | ipSAE | + cif + 同样本编号的 full_data PAE | `requests.jsonl` 行标了 `pae_required`、场景 `gates.s05.ipsae` 对该引擎 × 体系设了线，或下游任何要 PAE 的分析 | `ipsae` |

   - `pae_required` 由 `schedule` 按引擎 `pae_required_min_seeds` 逐行标注（协议 seed 数达到阈值），运行命令**必须带**
     `pae_run_flag`（如 `--need_atom_confidence true`）——没带开关时产物里根本没有 full_data，**已有结果无法事后补算，
     只能整批重跑**（5 个 seed 只收 cif + summary，`cache --requests` 拒登全部 5 份；补回 full_data 后 5 份均登记成功）
   - 不确定下游用不用 PAE 时按 `ipsae` 档：多回传的只是体积，缺了是整批重跑

1. **1 job 冒烟**：先跑一个真实作业，等它产出必需产物清单里的**全部**文件——`pack_results.sh … --check` 返回 0
2. 冒烟样本必须是**真实尺寸复合体**，且先验证 `torch.cuda.is_available()=True`——太小的样本跑在 CPU 上
   也不报错（小样本冒烟事后复盘可能根本没上 GPU）
3. 记录**冒烟基准**（速率 / 每 seed 耗时 / 显存 / **冷启动到首个 GPU 进程、首个产物的时间**），作为后续判异常与校准
   watchdog 阈值的参照；"Seed N completed in 2.1s" 这类秒完成是**失败假象**，先看 `ERR/`
4. **端到端首跑**（新主机 / 新场景 / 新引擎的第一次）：让冒烟 job 走完整条链「提交 → `--check` → 回传 →
   `recv_check.sh` → `accept_check.py` → `cache --requests` → `label`」，登记与打标都通过再放量——
   只验启动不验回传，问题会留到全量跑完才发现
5. 三验通过 → 再推全量；全量启动后同样执行 §2.3 的上 GPU 巡检
6. **每次启动有 3–4 min 固定加载开销**：成批任务一次加载循环处理（给目录），不要一 job 一启动（478 × 4 min ≈ 32 h 无效开销）

### 2.3 派单与进程存活

三种拉起方式，按环境选一种（共同点：进程**不能挂在会被回收的会话作用域上**）：

```bash
# A. systemd-run —— 经 ssh 会话派生的长任务首选：会话重建 / 命令退出杀进程组都不影响。
#    要跨「最后一次登出」存活，须先确认 Linger=yes（默认 no 时用户管理器随登出停止）
loginctl show-user <USER> -p Linger
systemd-run --user --unit <UNIT_NAME> --collect --working-directory=<dir> \
  bash -c '<cmd> > <log> 2>&1 < /dev/null'

# B. setsid —— 沙箱内长任务；必须是独立语句，不要接在 && 链后面
setsid nohup <cmd> > <log> 2>&1 < /dev/null &
echo $! > <pidfile>

# C. 前台快返回 —— 本机 agent 沙箱：后台执行通道会丢 GPU，子进程继承前台环境才有 GPU
nohup <cmd> > <log> 2>&1 < /dev/null & echo $!
```

**上 GPU 巡检**：启动后 30 s 做**第一次**查——

```bash
nvidia-smi --query-compute-apps=pid,used_memory --format=csv
```

见到本批 PID 即启动确认。没见到**不是失败**：每次启动有 3–4 min 冷启动加载（RFD4:604），以冒烟记录的冷启动窗口为准，
到窗口上界仍无本批 PID / 显存占用才算没启动（进程 CPU 极高 + GPU 查不到 = 回退 CPU，见下）。

| 现象 | 根因 | 对策 |
|---|---|---|
| 启动命令退出后几分钟进程消失（90 s 还活着，~5 min 死） | 裸 `nohup &` 被会话作用域 / 沙箱延迟收割（4 次以上） | A 或 B |
| 三个后台进程同时消失 | 命令退出杀整个进程组，nohup 只挡 SIGHUP；tmux / screen 仍在会话 cgroup 内 | A |
| rssh 超时重试后出现多个并行 driver | `a && b && setsid … & echo` 把整条链后台化 | B 用独立语句 |
| 文件没建、进程没起、无报错 | "生成脚本 + 启动"合成一条命令（2 次） | 拆成多条，分步执行 |
| 目录没建、runner 写失败、nohup 静默退出 | `cp` 失败短路跳过了后面的启动（2 次） | mkdir → cp → 启动分三条，启动后核实 |
| 远端 nohup 挂起 `TimeoutError` | stdin 未重定向 | `< /dev/null` |
| torch `Error 304` | 沙箱拦 CUDA init | `nohup setsid bash -c` 挂后台 |

- **沙箱丢 GPU 的症状**：进程 CPU 占用极高（实测 3700%）、`nvidia-smi` 查不到该进程、输出目录只有空 `ERR/`、
  跑数小时不出结果——torch 静默回退 CPU，不报错
- **GPU 怎么分，按运行环境定**（三选一，不混用）：
  - **有调度器（Slurm 等）**：由调度器按 GRES 分配，任务只认分到的卡，不自己 survey、不绑物理 UUID ⚠️
    （本机无调度器，规则未实证）；超额申请是排队而不是失败——"启动了没动"先查队列
  - **实验室裸机（多项目共用、无调度器）**：派单前 survey 空闲卡（显存占用 <100 MiB），把本批**锁定的 GPU UUID 写进
    dispatch.log**；不要写死 GPU 编号（枚举波动、撞车）；每卡单进程 round-robin。两批任务不要同时 survey——都会看到
    同一张"空闲卡"；两次 launch 之间等前一批占上显存（≥3 min，取冒烟冷启动窗口）或合并为一次 launch，否则共卡 OOM
  - **容器**：按 UUID 注入（`--gpus device=<UUID>`），容器名 / unit 名带批次号
- **批量任务一次启动**：加载开销固定，见 §2.2
- **派单即留痕（也是清理的唯一依据）**：命令原文、PID / unit 名、**容器 ID**（`docker run` 打印的 64 位 ID，或
  `--name` 起的本批次唯一名）、调度作业 ID、启动时间、日志路径、输出根 → 写进项目 handoff 的本轮记录；
  前缀只用来**命名**，不用来反查要停谁
- **让引擎收得到停止信号**：`docker stop` 的 SIGTERM 只送到容器 PID 1——入口写成 `--init` + `bash -c 'exec <engine> …'`
  （或引擎直接作入口）。中间隔一层 shell 包装（如 `bash -c 'python3 …; echo done'`）时信号到不了引擎，
  `stop` 等满宽限期才 SIGKILL，收尾逻辑一次都不执行（本机 Docker 29.1.3 实测，见 §2.7）
- **启动后核实实例数或幂等锁**：通道里的 `pkill` 正则经转义会失灵（显示杀掉、实际活着）——用 `pgrep` 精确复核
  （不用 `-f`）

### 2.4 判活与判完成

```bash
kill -0 "$(cat <pidfile>)" && echo alive                       # 判活首选：PID 文件
for p in /proc/[0-9]*; do readlink "$p/exe" 2>/dev/null; done | grep -F '<exe_path>'   # 按可执行路径
nvidia-smi --query-compute-apps=pid,used_memory --format=csv  # 在 GPU 上的进程
# 产物实数（mol1 / opendde 布局）：逐作业 summary 数，与 requests.jsonl 对照——不是全目录一个总数
find <out_root> -name '*summary_confidence_sample_*.json' -printf '%h\n' | awk -F/ '{print $(NF-2)}' | sort | uniq -c
# 配对齐全核对：pack_results.sh <out_root> <need> --check（经 ssh 由 stdin 送入，见 §2.6），缺的逐份点名
tail -n 5 <log>; ls <out_root>/ERR/ 2>/dev/null | tail          # 终结标记 + 失败目录
```

- **判活**不用 `pgrep -f`（自匹配当前 shell；一个战役内踩了四次）
- **两份清单各管一段**：
  - **派发**按 `requests.jsonl` 核对——它是实际要跑的（新提交）作业集合；`evaluation.jsonl` 里的历史复用行不在远端
  - **整体交付**按 `evaluation.jsonl` 汇总——新结果 + 历史复用结果的完整预期集合
  - 两边都不要手写"每 job N 个 seed"：自适应补种子、历史复用会让**每个作业的预期 seed 数不同**
- **判完成三件套**：
  1. 逐作业产物实数 + 必需产物配对齐全（目录数会被 docker 自动建的空目录虚高）。**两类文件总数相等不等于配对正确**：
     一个作业两个预期 seed，cif 与 summary 各 2 份，实际只有 1 对样本编号对得上
  2. 日志尾部出现终结标记（`.out` 的 STOP / Final、ALL_DONE 标志、队列退出）；**写入中的文件不算完成**
  3. 进程已退出且 `ERR/` 无新增
- **"Seed N completed" 在失败时照常打印**——真成功 = Results saved + 任务级 DONE + 输出文件可解析
  （崩溃会留空壳文件：存在 ≠ 有效）
- **退出码不作依据**：内核扩展失效崩溃时退出码仍为 0；`… | tee log` 会吞掉前段退出码（要取就紧跟 `${PIPESTATUS[0]}`）
- **对账一律 `find`**：glob 层级笔误（3 层 / 4 层）已三犯，文件完好却虚报 0
- **总量验收 = 逐项匹配**：应跑集合取自 `evaluation.jsonl` 的（引擎, 协议, 作业, seed, sample），实跑取自对回传包的
  扫描，两边**逐项配对**后分别列出「缺失」与「额外」——不是比总数。E2 归属核验——文件名 / 任务名前缀属于本批清单
  （跨项目共用目录时邻项目产物会被算进来）。本地用 `scripts/accept_check.py`，远端用 `pack_results.sh --check`（§2.6）
- **幂等跳过要带校验**：缓存 mtime ≥ 源终结文件 mtime 才跳过；改算法 / 续跑后失效所有层级缓存（2 次残缺缓存被永久复用）

### 2.5 保活、监控与让路

- 长战役：本机 keepalive + 远端 watchdog（crontab `*/5` + `@reboot`），**停滞阈值按冷启动校准**
  （3090 冷启动 + 25 seeds 首 cif >10 min，原阈值死循环错杀）；watchdog 只处理本批登记的容器 ID，停止走 `docker stop`（§2.7）
- **远端长任务自治**：拉起后不依赖本地连接（断流 110 min 不影响）；连接窗口短促时用幂等重试器抓窗口
- **守护模板四件**：真 SSH 探活（`echo` 验证回显）+ 幂等检查 + `pgrep` 防双跑 + 自动拉回
- **通道限速**：连续多次并发连接会打满远端 sshd（banner error / No existing session）——重试风暴后静置 ≥60 s 再单发
- **断网期别把通道失败当脚本 bug**："ALL RETRIES FAILED" 实为远端脚本根本没部署上——先查远端文件 / 日志
- **启动 GPU 任务前三步核对**：读 handoff 尾部 + 全机 `nvidia-smi` + `systemctl --user list-units`
  （跳过这三步曾超 6 卡约 19 分钟）
- **巡检快照**：每次记一行（时间 / 在跑 / 已完成 / 异常），下一轮先对上一轮；快照保鲜期 ≤ 1 巡检周期
- **让路必须有回执**：移交无回执 = 未移交；对方确认接手前自己不撤监控
- **多项目共存绝不 `docker ps -q | xargs docker kill`，也不按名字前缀 `grep | xargs docker kill`**——同一项目的
  不同批次共用前缀，会一起被杀（§2.7）

### 2.6 回传与验收

`<need>` = §2.2 定下的必需产物清单（`summary` / `struct` / `ipsae`）。三个脚本配套：远端 `pack_results.sh`（脚本正文走
ssh 的 stdin，远端不落地文件）、本机 `recv_check.sh`（收包确认）、本机 `accept_check.py`（按清单逐项验收）。

```bash
# ① 远端：逐份核对配对产物 → 清单内文件逐个 SHA-256 → 打包（缺文件即非零退出，不出半截包）
ssh -i <DEPLOY_KEY_PATH> -p <REMOTE_PORT> <USER>@<REMOTE_HOST> \
    'bash -s -- <out_root> <need>' < skills/remote-compute/scripts/pack_results.sh > results.tar.zst.part

# ② 本机收包：zstd -t → 解包 → 逐项 SHA-256 核对，全部通过 .part 才转正为 results.tar.zst
bash skills/remote-compute/scripts/recv_check.sh results.tar.zst.part <unpack_root>

# ③ 按清单逐项验收（引擎 × 协议 × 作业 × seed × sample）：列缺失 / 额外 / 缺结构 / 结构不可用 / 缺 PAE /
#    PAE 维度 / 原子数组 / 归属冲突；--need 与打包档位一致；通过后再 cache 登记
python3 skills/remote-compute/scripts/accept_check.py --scenario <scenarios/<id>/> \
    --requests <plan>/evaluation.jsonl --root <unpack_root> --need <need>
```

退出码：`pack_results.sh` 2 用法 / 3 没有任何 summary / 4 配对产物不全 / 6 悬空软链 / **7 作业名错配**（目录
作业名 ≠ summary 文件名）；`recv_check.sh` 2 前提不满足 /
3 包截断或损坏 / 4 解包失败 / 5 逐项不符（SHA-256 不符、**清单 ↔ 哈希清单覆盖不一致、解包出现清单外文件或软链**）；
`accept_check.py` 1 不通过 / 2 输入错误（空评估清单、reused 非布尔、未知体系、冲突选项、档位与归档不一致）。

- **作业名错配不认领（v0.9.32 P1）**：目录 `J` 里放一套 `J_rerun_*` 文件（重跑后缀 / 合并目录 / 拷错位置）时，
  核心 `scan_records` 不认领并记下两边名字；`pack_results.sh` 源端就拦（退出码 7）；`accept_check.py` 单列
  「作业名错配」。修复前这类文件会被当成 J 的结果登记进缓存、下一轮全量复用。**历史批次若用过重命名 / 重跑
  后缀，先只读核对每条缓存的 `job_name` 与各文件名，只复查有差异的记录**
- **full_data 完整性用核心共享校验（v0.9.32 P1-b；v0.9.33 补 ±inf）**：JSON / 非方阵 / `atom_plddt` 类型错 /
  非有限数值（NaN、±inf——`1e999` 读进来就是 inf）一律算无效——文件在却损坏不是「不需要 PAE」，验收与登记
  都点名并拒绝（修复前非列表被记成没有数组、检查被跳过，坏文件一路登记复用，到打标才 INCOMPLETE）。
  缺文件在不需要 PAE 时仍合法
- **档位随归档保存，解析顺序固定（v0.9.33 P1-a）**：`pack_results.sh` 写 `.ship/need.txt`；`accept_check.py`
  **先读归档 → 核对显式 `--need`（与归档不一致即退出 2）→ 定最终档位 → 再统一处理旧参数与冲突**。
  最终档位是 `struct` / `ipsae` 却叠加 `--summary-only`、最终档位是 `summary` 却叠加 `--require-pae`，一律
  退出 2（修复前先查命令行冲突、后读归档，归档带来的新约束没重新参与冲突检查，归档 `ipsae` + `--summary-only`
  能 5/5 通过）；档位文件内容非法退出 2；没有 `.ship/need.txt` 的历史包保留原合法用法
- **回执逐项计数（v0.9.33 P2；v0.9.34 P3 统一口径）**：JSON 的 `checks` 与文本回执按「适用 / 实际执行 / 通过 /
  未执行 / 跳过」逐项列出，**每一项都满足 `applicable = executed + not_executed`**，`skipped` 单列政策上不在
  适用范围的行（精简包 / 没带 full_data）；计数取**实际执行处**（上游缺结果、缺结构、full_data 无效导致走不到
  检查的行记 `not_executed`，既不算执行也不算通过），维度与原子数组是两个独立判断（同时错时两类都点名）；
  各项 JSON 字段一致（`name / applicable / executed / passed / not_executed / skipped / skip_reason`）；
  零条可验（全部复用 / 无新结果）时明确显示，不再虚报执行过

- **改过这三个脚本就跑回归**：`python3 skills/remote-compute/scripts/selftest_rc.py`（合成数据：逐项验收 108 项 /
  打包收包 34 项 / 端到端 11 项，CI 同跑）；本机有 Docker 时加 `--docker <含 python3 的镜像>` 复现 §2.7 的
  `docker stop` 语义（8 项）

- **为什么不能只看 `zstd -t`**：`tar … | zstd` 管道里 `tar` 因清单文件缺失报错时，管道退出码和 `zstd -t` 仍都是 0，
  包里却少文件（v0.9.26 复核，本地可复现）。所以打包端 `set -euo pipefail` + 清单内每个文件先过 `sha256sum`；本地
  `.part` → 完整性测试 → 解包 → `sha256sum -c` 逐项核对，通过才改名确认。截断、篡改、少成员都确认不了，
  `.part` 原样保留供排查
- **清单在输出根内生成、成员是相对路径**：用绝对路径生成清单，归档会把宿主机的目录层级一起带进来
- **布局适配**：`pack_results.sh` 的文件名模式按 mol1 / opendde 布局写（`<job>_summary_confidence_sample_<n>.json`）；
  AF3 等布局（场景 `results.layout` / `full_data_glob` 不同）先改脚本顶部的模式再用。`accept_check.py` 走核心的
  布局解析，不限布局
- **可用性核对（不止「文件在、哈希对」）**：`accept_check.py` **实际解析结构**（复用核心 geometry 的 Biopython 入口：
  空 CIF / 截断 / 写坏 → 「结构不可用」——这类文件打包收包哈希全过，到几何 / ipSAE 才炸），**核对体系声明的链
  全部在**（链 id 错位 / 缺链的 CIF 能过解析与 token 计数，到 ipSAE 按链对取读数才报错），并把 PAE 方阵维度与
  **结构的 token 数**、`atom_plddt` 长度与**结构原子数**核对——2×2 占位矩阵 / 截短的原子数组都能过「有效方阵」，
  ipSAE 一算就报错，验收就拦。**这两项只要包里带了 full_data 就查，不受「要不要 PAE」门控**；JSON 的
  `checks` 逐项列「适用 / 实际执行 / 通过 / 未执行 / 跳过」（v0.9.31 起；旧版本的 `checks_executed` /
  `checks_skipped` 已废弃，迁移方式：读 `checks` 里各项的 `executed` / `skipped`），「验收通过」可被追问。
  这些 + 逐项配对**决定该批能否作为清理依据**（§2.7）
- **打包档位透传**：`accept_check.py --need <need>` 用 `pack_results.sh` 同一个档位——`summary` ≙ `--summary-only`
  （跳结构 / 维度），`ipsae` ≙ `--require-pae`。命令行与归档都没给档位时按清单行 / 场景线判定要不要 PAE，但
  **带了 full_data 的错维度照样点名**（没人要求 PAE 时它只是不该出现在包里的坏文件）
- **结构只认本作业的文件**：目录里混入别作业的同编号 CIF（共用目录 / 拷错位置）→ 核心 `scan_records` 不认领、
  按缺结构报；打包端的配对核对同样只认 `<job>_sample_<n>.cif`——两头都不拿别家文件顶替。**标准布局
  （mol1 / opendde 且无 `path_regex`）下目录里没有任何带编号结构时即缺结构**（v0.9.33 P1-b）：唯一合法的 CIF 是
  `<job>_sample_<n>.cif`，不再走「单样本目录」回退去拿排序首个（修复前一份无编号的 `other.cif` 会被本地直读
  认领，登记 5 条且结构指向别家文件、打标 PASS）；AF3 单样本目录与显式自定义布局保持各自规则
- **清单每行都要在场景里对得上（v0.9.33 P2）**：引擎 / 协议 / 体系必须在场景声明，且协议声明的引擎要包含该行
  `engine_key`；否则退出 2 并带 `<清单路径>:<行号>`（修复前体系显式合法时不存在的协议照样通过，未知
  `engine_key` 直接抛未捕获异常）
- **清单体系必须与协议声明一致，同键多行先核对体系与输入身份（v0.9.34 P1-2）**：协议**声明了固定体系**时，
  清单只能省略（继承协议）或填同一个——显式填另一个已声明体系即退出 2 并带 `<清单路径>:<行号>`；
  同一 `(引擎, 协议, 作业, seed)` 的多行若体系不同或输入指纹不同，同样退出 2 并列出冲突行。
  修复前同一键取**最后一行的体系**：先三元后二元 5/5 通过、对调则 0/5，验收与打标还能各自采用不同体系；
  现在结论与行顺序、多份清单的传入顺序无关，体系与指纹都一致的多份历史测量照常保留。
  核心 `label` / `geometry` 用同一口径（`load_request_map(paths, scn=…)`）
- **同一键不得对应多个候选 ID（v0.9.36 P1-1）**：同一条输入换用两个候选 ID 复用同一历史作业时，合并清单会让
  同一候选从 PASS 变成 DROP（预期 seed 数也一起缩水）——三个入口统一拒绝并列出冲突 ID、文件名与行号；如需合并
  别名须显式记录代表 ID 与别名，不得靠读到的第一行决定归属。**验收端与核心共用同一套清单校验**：同键候选 ID /
  体系 / 指纹 / 复用身份冲突一律退出 2；补跑行 `superseded` 点名的旧作业同样从验收的预期集合移除（补跑返回前
  0/1、返回后 1/1），验收与评估因此对同一组结果给出一致结论。
- **被替代关系按记录核对，不能按作业名整组移除（v0.9.37 P1）**：两个候选共享历史作业名（或同一输入有独立复跑
  路径）时，旧版按 `(引擎, 协议, 作业名, seed)` 整组移除会让另一候选从 5/5 缩成 3/3、中位与结论翻转，5 个全
  重名时整行消失。`superseded` 现在保存 `fingerprint` / `base_fingerprint`，`load_request_map` 按记录判断
  替代（不同输入不互替、同 seed 不同有效路径只排除被点名的那条、无路径旧行须身份齐全），移除后核对预期 seed
  集合未被缩小（缺 seed 直接报错，请重新 `schedule` 生成完整清单）；**不要靠修改评分阈值规避**。
- **身份未核实的异常结果不得顶替补跑（v0.9.37 P2）**：seed 被改错、缺配套哈希、缓存 `iptm` 被改、`engine_key`
  缺失或未知时，异常路径会被隔离并写入 `superseded`；补跑返回前只扫新目录、扫共同父目录，或
  `accept_check.py`（回执 `n_new=1, n_ok=0`、退出 1；`--need` 只接受 summary / struct / ipsae 打包档位，不是
  任务数），都保持 PENDING（0/1），补齐后才转为 PASS（1/1）。共享父目录里残留的旧异常文件不要再靠改阈值或
  重新打包掩盖。
- **身份未经核验是默认状态，类型异常的早退分支也不归属（v0.9.38 P1）**：seed 被改错且 `pae_sha256=null` /
  `iptm` 存成字符串 / `engine_key=[]` 这类结构损坏的缓存行，旧版在结构检查处早退、不带不可信标记，调度器按
  自报 seed 归属，真正要补的 seed 沿用旧作业名且无补跑标识——补跑返回前扫共同父目录就 OK / PASS 5/5、验收
  1/1。现在只有按当前布局核实过作业名与 seed 的记录（`identity_verified`）才能按 seed 归属，其余按输入指纹
  隔离并写进 `superseded`；六种变体在补跑前两种扫描范围都是 PENDING 4/5、几何缺 1、验收 0/1。
- **同一结果路径既有完整登记又有坏副本时只隔离坏副本（v0.9.38 P2-§2）**：坏副本（`seed=null`）的路径另有
  已核验的完整登记 → 路径照常复用，不再写进 `superseded`（修复前排除集合跨 seed 生效，新作业全部收齐后仍
  4/5）；坏副本的指纹 / summary 哈希与已核验登记矛盾 → 来源冲突中止。若同一路径既出现在复用行又出现在
  `superseded`，计划会直接报错——先核对原始登记并重新生成计划，仅缩小扫描范围不能解决。
- **多份清单合并时验收只要求本轮补跑（v0.9.38 P2-§3）**：旧提交 + 补跑 + 同名独立复跑三份调度器原生清单
  合并，验收按来源文件 + 行号消费核心保留行，被替代的旧提交不再多算（修复前 1/2、退出 1）；五种合并顺序都
  是 1/1、打标 5/5、6 份读数。仍建议只用最新完整 `evaluation.jsonl`。
- **每批结果只从一个真实目录登记（v0.9.39 P1）**：同一结果经软链接目录 / 硬链接再 `cache` 登记一次，旧版会
  当成独立读数计两次（10 份算成 15 份，中位数 0.475 → 0.90，DROP → PASS）。现在按读取期间的物理身份
  （设备号 + inode）归并，别名只算一份；合并多份缓存前核查重叠来源，同一物理文件的归属 / 配套登记矛盾会报冲突。
  登记指纹与当前输入重算不一致的记录（如 `base_fingerprint` 被改成另一候选的）会被隔离并补跑——对来源可疑的
  缓存用原始提交清单重新登记，不要靠调整缓存顺序消除差异。
- **每次计划用新的 `--out`（v0.9.39 P2）**：`schedule` 发现输出目录的作业目录里有不在本轮清单内的旧输入文件时
  直接拒绝并说明位置（不自动清空）；复用旧目录曾出现清单 0 份、目录 5 份，整目录同步会混入旧任务。部署前核对
  `requests.jsonl` 的输入集合与实际派发路径一致，包括本轮零提交的情况。
- **缓存行路径字段类型异常（数字 / 数组 / 对象）不会再让补跑清单崩溃（v0.9.39 P2）**：原值与行号留在
  `cache_audit`，坏值不进排除集合、补跑标识保留，补齐后验收 / 打标 / 几何正常；历史清单里的坏路径给带文件与
  行号的诊断。请用可信输入和结果重新生成有问题的缓存。
- **同一键不得混用「本轮新提交」与「历史复用」两种身份（v0.9.35 P1-2）**：归属有歧义（新结果与登记路径无法
  区分）→ 验收退出 2、打标 / 几何拒绝，并列出冲突行；指纹一条有一条无同样拒绝。修复前沿用首行的 `reused`：
  合并首轮与复用轮清单时标签随 `--requests` 顺序翻转（10 条读数 / 0.50 / REVIEW ↔ 5 条 / 0.90 / PASS）。
  **请使用覆盖本轮新提交与历史复用项的最新完整 `evaluation.jsonl`**，不要合并首轮与复用轮清单；不同协议、
  不同 seed 与多条合法复用登记（指纹一致）的合并照常保留。验收与评估因此对同一组结果给出一致结论。
- **一份物理结果只认领一次**：同一结果文件被清单里两行（同名同 seed 的 s05 + s1 是典型，合并历史清单时出现）同时
  认领时，明确报「归属冲突」，不再两边都算通过。同名同 seed 的多行若五元组相同（历史复跑）仍只算一份；
  历史复用行带登记 `result_path`，不参与认领。冲突未解决前不登记、不清理
- **收包三方核对**（`recv_check.sh` 转正前）：① `filelist.txt` ↔ 哈希清单——清单里每个文件有且只有一条哈希记录、
  哈希记录不超出清单（`sha256sum -c` 只核对哈希清单里有的条目，缺行的文件查不出）；② 解包产物 ↔ 清单——不得出现
  清单外文件（防夹带）；③ 解包产物不得含软链
- **软链在源端处理**：`pack_results.sh` 发现清单里的软链一律按实体入包（`tar -h`，哈希与归档同样跟随软链、两端一致）；
  悬空软链明确报错（退出码 6）——不再拖到收包端才暴露
- **只做 ipTM 汇总才用精简包**（`summary` 档 + `accept_check.py --summary-only`，同时跳过结构 / PAE 维度核对）。
  做 ipSAE、或 `requests.jsonl` 标了
  `pae_required`，必须用 `ipsae` 档——`pack_results.sh` 在打包前逐份核对配对的 full_data，缺了直接拒绝（退出码 4）。
  冒烟 job 也能这样在**放量前**发现"运行端没带 PAE 开关"
- **验收用 `evaluation.jsonl`，不是 `requests.jsonl`**：后者只有新提交作业，会漏掉历史复用的 seed。`accept_check.py`
  报「缺结构」= 同一样本编号的 CIF 不在（核心不拿别的样本顶替）；「缺 PAE」逐清单行判定依据（清单行 `pae_required` /
  场景 ipSAE 线 / `--require-pae`）；「额外」默认不通过（`--allow-extra` 放行，仍列出）。它只做体检，登记级核验仍由
  `cache --requests` 执行- **瘦身**：只收必需产物清单里的层，排除巨型中间文件（全 PAE 矩阵：151 候选 28 GB → 3.9 GB；`zstd -3 -T0` 3.48×）；
  `tar --exclude` 的通配符跨 `/` 会误杀 seed 级 summary（已两次），用精确清单不用 exclude
- **中转慢就绕开**：内网推到中转节点 + 手动拉；GB 级先解决网络（SFTP 分块不可行）
- **解包根用新目录**：与旧包混层会让逐项验收把旧结果算成本批的；嵌套打包要二次解压
- **软链实体化**：指向远端的软链必须在本机同路径落实体，交付前 `ls -L`（250 个结构断链的教训）
- **回传完成的定义**：`recv_check.sh` 确认（完整性 + 逐项 SHA-256）**且** `accept_check.py` 按清单逐项通过，缺一不算

### 2.7 清理

只处理**派单时登记过的句柄**（§2.3），逐个核对归属后再停；前缀只用于命名，不用于反查要停谁。

```bash
# 容器：用派单记录的容器 ID / 本批次唯一名，先核对归属，再正常停止（SIGTERM + 宽限期收尾，超时才 SIGKILL）
docker inspect --format '{{.Name}} {{.State.StartedAt}}' <CONTAINER_ID>
docker stop -t 30 <CONTAINER_ID>

# systemd unit：按 unit 名停；PID 方式：先查身份再发 TERM
systemctl --user status <UNIT_NAME> && systemctl --user stop <UNIT_NAME>
ps -o pid,user,etime,cmd -p <PID> && kill <PID>

# 调度器：按作业 ID 撤销 ⚠️（本机无调度器，未实证）
<SCANCEL> <JOB_ID>
```

- **不按名字前缀批量杀容器**（`docker ps --format '{{.Names}}' | grep '^<CONTAINER_PREFIX>_' | xargs docker kill`）：
  同一项目的多个批次共用前缀，一次清理会把还在跑的其它批次一起杀掉；`docker kill` 默认发 SIGKILL，引擎的收尾逻辑
  （写终结标记、flush 缓存）一次都不执行
- **先正常停止，等收尾**：`docker stop -t <秒>` 先发 SIGTERM，引擎可以写完当前 seed / 终结行；`docker kill` 只用于
  已挂死、宽限期后仍不退的容器
- **前提是信号送得到引擎**：`docker stop` 的 SIGTERM 只送到容器 PID 1，入口要写成 `--init` 或 `exec <engine>`（§2.3）。
  中间隔着 shell 包装时引擎收不到信号，`stop` 等满宽限期才 SIGKILL，收尾照样不执行（本机 Docker 29.1.3 实测：
  带 `exec` 的 0.2 s 内写出收尾标记；隔着包装层、或 PID 1 不处理信号的，等满 10 s 被杀）
- **`pkill -f` 自匹配**（5 次以上）：pattern 与当前命令行文本重合 = 杀掉自己的会话；方括号只保护模式串本身，
  命令里其它位置出现靶字符串照样自杀——改按 PID
- **杀 GPU 进程前先查身份**：曾误杀外部 cryoSPARC 致其需重启
- **容器产物常是 root 属主**：合并 / 删除需 `sudo chown` / `sudo mv`；不要 `2>/dev/null` 吞权限错误（造成"全 FAIL 假象"）
- **半截输出 / 空壳目录 / 中断日志先清再重启**，重跑目录用 `_retry_` 不覆盖；传输残留与部署中间产物及时删并留清单
- 清理的验收门槛 = §2.6 **全绿**：逐项配对齐全 + 结构实际解析通过 + PAE 维度与结构 token 数一致 + 无归属冲突 +
  收包三方核对通过。哈希对、文件在都不够——结构不可用 / 维度不符的批次清了原件就只能整批重算；
  「归属冲突」未解决前同样不清理
- 清理前确认产物已回传并通过上述验收；清理后记一行（清了什么 / 留了什么）；`.ship/` 是打包清单，验收后可随远端中间产物一起清

## 3. 高频坑速查

| 症状 | 根因 | 处置 |
|---|---|---|
| 进程 CPU 极高、`nvidia-smi` 无该进程、空 `ERR/`、数小时无结果 | 后台进程丢失 GPU 访问，torch 静默回退 CPU | 前台快返回拉起 + 按 §2.3 巡检上 GPU |
| 启动几分钟后进程无声消失、无 OOM 痕迹 | 会话作用域回收 / 沙箱延迟收割 | `systemd-run --user` 或 `setsid` |
| "已启动"但其实零进度 | 凭发射动作宣布完成 | 三验（进程 + 产物 + 日志） |
| 产物数对得上、内容却是别项目的 | 共用目录混入邻项目产物 | E1 对账 + E2 归属核验 |
| 退出码 0 但没有产物 | 崩溃被退出码 / 管道掩盖 | 只认产物实数；`PIPESTATUS` 紧跟管道 |
| 守候脚本不触发 / kill 后会话自己断了 | `pgrep -f` / `pkill -f` 自匹配 | PID 文件、`/proc/*/exe`、精确 PID |
| 回传解压失败 / 结果对不上 | 半截残留未校验；`--exclude` 误杀；管道吞错 | `.part` + `recv_check.sh` 逐项 SHA-256；精确清单 |
| 冒烟通过、全量结果异常 | 冒烟样本太小没暴露问题 | 真实尺寸 + 验证 cuda 可用 |
| 连接被拒 | 密钥 / 端口不对，不是主机重置 | 专用密钥 + 端口 + `IdentitiesOnly` |
| 多次重试后远端 sshd 拒连 | 并发连接打满 sshd | 静置 ≥60 s 再单发 |
| 启动 30 s 后 `nvidia-smi` 查不到进程 | 冷启动固定加载 3–4 min，还没进 GPU 阶段 | 按冒烟冷启动窗口判异常，超窗再排查 |
| `systemd-run --user` 的任务随登出消失 ⚠️ | 未开 linger，用户管理器随最后一次登出停止 | `loginctl show-user <USER> -p Linger` 先确认 |
| `zstd -t` 通过、包里却缺文件 | `tar \| zstd` 管道吞了 `tar` 的报错 | `pack_results.sh` + `recv_check.sh` 逐项 SHA-256 |
| `cache --requests` 拒登全部结果 | 回传只收 cif + summary，没带 full_data PAE | 远端有就用 `ipsae` 档重传；没有只能带开关重跑 |
| cif 与 summary 数量相等仍配不上 | 按总数对账，没有逐项匹配 | `accept_check.py` 按 `evaluation.jsonl` 列缺失 / 额外 |
| 一清理，同项目另一批也没了 | 按名字前缀批量 `docker kill` | 按登记的容器 ID 逐个 `docker stop` |
| `docker stop` 每次都等满宽限期 | 引擎不是 PID 1 且没 `--init`，SIGTERM 被包装层挡住 | 入口用 `exec <engine>` 或 `--init` |
| 文件在、哈希对，下游却解析不了结构 | 空 CIF / 截断文件能过打包收包哈希 | `accept_check.py` 实际解析结构（结构不可用类） |
| ipSAE 一算就报维度错 | PAE 是合法方阵但维度 ≠ 结构 token 数 | `accept_check.py` 按 token 数核对维度 |
| 一个作业报 2/2 通过但包里只有一份结果 | 同名同 seed 被两个协议的清单行认领 | 每份结果只认领一次，其余报「归属冲突」 |
| 收包转正了，但清单里有文件没有哈希记录 | `sha256sum -c` 只核对哈希清单里有的条目 | `recv_check.sh` 三方核对（清单 ↔ 哈希 ↔ 解包产物） |
| 收包端 SHA-256 失败，源头是软链 | 源端 CIF 是软链、目标没随包 | 打包端 `tar -h` 落实体；悬空软链退出码 6 |
| 验收 0/0 通过，结果明明在 | 评估清单是空文件 | 空清单 = 输入错误（退出码 2）；传 schedule 产出的 evaluation.jsonl |
| 验收通过，下游用了别的作业的 CIF | 同目录混入别作业的同编号 CIF | 只认 `<job>_sample_<n>.cif`；对不出唯一一份按缺结构报 |
| 验收通过，ipSAE 报链对 / 原子数组错 | CIF 链 id 错位或 `atom_plddt` 截短 | 验收核对必需链 + `atom_plddt` 长度 = 结构原子数 |
| 没人要求 PAE，错维度却默认通过 | 维度核对被「要不要 PAE」门控 | 带了 full_data 就查；`--need` 透传档位；看 `checks` |

完整排错索引（135 条，含 v0.9.26 / 27 / 29 复核新增；引擎相关症状给指路）见 [references/troubleshooting.md](references/troubleshooting.md)。

## 4. Agent 行为自律（执行远端任务时）

GLP1R「Agent 行为教训索引」五类失误全部与远端执行有关，每类都有独立复现：

- **跨项目先例先检索**："引擎限制"类论断落笔前 grep 同工作区 + 官方源码（曾断言"某引擎无 PAE"，实为命令漏开关）
- **观察 → 定论别过快**："只有 1 seed"实为轮转、"主机重置"实为密钥错——观察性结论标"未验证"再下结论
- **宣布未验证 = 没做**：报"已安排部署"实为零进度——三验之前不写"已完成"
- **跨会话事实以远端实测为准**：不信本地记忆、不信另一会话的"已装好"
- **放量前不冒烟**：远端 / 新 schema 强制 1 job 冒烟，首 job 验证不可跳过
- **手写 ad-hoc 部署链一律清算**，改走成熟模式（两阶段 MSA + 每卡单进程 + `setsid nohup` + 终结标记）
- **同一文件多个编辑不并行；不编辑正在运行的脚本**；后台 Python 加 `-u`（stdout 整块缓冲会让日志迟迟不出）

## 5. 经验回流（让这一页越来越准）

- 新踩的坑**先记项目 handoff**（既有规则：每项目独立 handoff），随后**回流本技能**：排错索引加一行
  （症状 → 根因 → 处置 → 出处 → 复现次数）
- **同一症状第二次出现 → 升级为铁律**（§1），并检查上游流程缺了哪道验证——排错索引 §0 的复现次数排行就是
  这么来的（`pkill -f` 5 次以上、`pgrep -f` 4 次以上、裸 `nohup` 收割 4 次以上、对账 glob 三犯、总量验收三犯）
- 教训写**"原理 + 场景"双条**（场景绑定的教训换个语境就失效：身份核验不只用于交付，对账 / 验收都要做）
- 成功经验同样回流：可复用的命令模式、验证手段，写进 §2 对应阶段并标注实证出处
- 回流时机：周期回顾（`periodic-review`）扫 handoff 时顺带核对本技能是否漏了新教训
- 主机地址 / 端口 / 密钥路径 / 真实容器名**不进公开库**，只留占位符；真实值在项目 handoff

## 6. 产出清单（一次远端执行应留下的痕迹）

```text
<project>/runs/<batch_id>/
├── host_profile.txt     # 主机档案快照：nvidia-smi -L、驱动、CUDA、镜像 digest、挂载
├── dispatch.log         # 派单命令原文、PID / unit 名、容器 ID / 作业 ID、启动时间、日志路径、输出根、锁定的 GPU UUID
├── smoke.md             # 冒烟记录：命令、速率、cuda 验证结果、冷启动到首个 GPU 进程 / 首个产物的时间
├── verify.md            # 三验记录 + E1 矩阵对账 + E2 归属核验
└── transfer.md          # 回传记录：必需产物档位、文件数、归档哈希、逐项 SHA-256 结果、accept_check 结论、ls -L 结果
```

以上记录同时摘要点进项目 handoff 的对应轮次（跨会话的唯一真相源仍是 handoff）。

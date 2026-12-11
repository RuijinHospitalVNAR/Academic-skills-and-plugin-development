---
name: remote-compute
description: >
  远端服务器计算任务与本机后台长任务的**执行层**规范：连接档案 → 传输 → 冒烟 → 派单 → 判活 → 判完成 →
  回传验收 → 清理/让路，外加症状→根因→处置的排错索引与 Agent 行为自律。Use when 用户要在远端 GPU 服务器
  或本机后台启动、监控、回传、排查长任务（结构预测 AF3/Mol-1/OpenDDE、MD 模拟、批量推理），或任务出现
  "启动了没结果 / 进程消失 / 疑似跑在 CPU / 退出码 0 但无产物 / 回传半截 / 会话被杀"等症状，或问"远端怎么跑、
  怎么确认跑完了、ssh 断了怎么办、放量前要做什么"。关键词：远端、远程、服务器、主机、后台任务、长任务、
  nohup、setsid、systemd-run、tmux、ssh、GPU、派单、放量、冒烟、判活、判完成、三验、对账、回传、收包、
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
2. **判完成看产物实数**——退出码、文件存在性、目录计数都不作依据；以终结标记 / 逐 job 产物为准
   （"2380 done" 实为 608，TNFR1:397；退出码 0 假成功 2 次，Mol-1:505）
3. **禁止裸 `nohup &`，启动 30 s 后证明它在 GPU 上**——会话作用域 / 沙箱会无声收割后台进程（4 次以上，
   TNFR1:285）；沙箱后台通道会丢 GPU、torch 静默回退 CPU（gpcr:701）。拉起用 `setsid` / `systemd-run --user`，
   `nvidia-smi` 见到该 PID 才算启动
4. **判活与清理不用 `pgrep -f` / `pkill -f`**——自匹配 = 守候脚本永不触发 / 会话自杀（4–5 次以上，ignar:861）；
   按 PID 文件、`/proc/*/exe`、`nvidia-smi`
5. **放量前 1 job 冒烟**——真实尺寸 + 先验证 `cuda.is_available()`（348 job 全灭，GLP1R:610-612）
6. **总量验收禁令**——`find | wc -l` 出数 ≠ 在跑 ≠ 跑完：E1 矩阵对账（应跑 × 实跑）+ E2 归属核验
   （邻项目 3,575 cif 被算进来，GLP1R:716-720；三犯）
7. **回传收包必校验**——字节数 + 完整性测试；软链实体化后 `ls -L`（半截残留误判，TNFR1:463）
8. **跨会话以远端实测为准，让路必须有回执**——不信本地记忆（另一会话已装好、本会话重传 2.39 GB，
   GLP1R:593）；无回执 = 未移交（348 job 滞留两天，GLP1R:614-616）；状态快照保鲜期 ≤ 1 巡检周期

关键默认值表（实证出处）：

| 项 | 默认值 / 口径 | 出处 |
|---|---|---|
| 连接 | 专用部署密钥 + 非标准端口 + `IdentitiesOnly=yes`；连接失败 ≠ 主机重置 | GLP1R:544-547 |
| 启动后验证上 GPU | 30 s 后 `nvidia-smi --query-compute-apps=pid,used_memory` | Mol-1 / gpcr / TNFR1（2026-09-17） |
| 进程拉起 | `setsid` 独立语句 或 `systemd-run --user --collect`；禁裸 `nohup &` | TNFR1:285（第四次）；RFD4:1379 |
| 启动前三步核对 | handoff 尾部 + 全机 `nvidia-smi` + `systemctl --user list-units` | RFD4:1464 |
| 放量前冒烟 | 1 job，真实尺寸，cif + summary 双件后才推全量 | GLP1R:662 |
| 两次 launch 间隔 | 等前一批占上显存（≥3 min）或合并为一次 | HER3:44 |
| 判完成 | 逐 job 两件套 `find` 计数 + 终结标记（`.out` STOP/Final、ALL_DONE） | TNFR1:397；MD:396-409 |
| 对账工具 | 一律 `find`（glob 层级笔误三犯） | GLP1R:745 |
| 总量验收 | E1 矩阵对账 + E2 归属核验 | GLP1R:716-720 |
| keepalive / watchdog | crontab `*/5` + `@reboot`；停滞阈值按冷启动校准；只杀自家容器名 | TNFR1:403-405,419 |
| 通道重试 | 失败风暴后静置 ≥60 s 再单发 | ignar:760 |
| 回传压缩 / 校验 | 只收 cif + summary，`zstd -3 -T0`（3.48×）；`stat` 字节数 + 完整性测试 | vnar-feature:1699；TNFR1:415 |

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

1. **1 job 冒烟**：先跑一个真实作业，等它产出 cif + summary 双件
2. 冒烟样本必须是**真实尺寸复合体**，且先验证 `torch.cuda.is_available()=True`——太小的样本跑在 CPU 上
   也不报错（小样本冒烟事后复盘可能根本没上 GPU）
3. 记录**冒烟基准**（速率 / 每 seed 耗时 / 显存 / 冷启动首产物时间），作为后续判异常与校准 watchdog 阈值的参照；
   "Seed N completed in 2.1s" 这类秒完成是**失败假象**，先看 `ERR/`
4. 三验通过 → 再推全量；全量启动后同样执行 §2.3 的 30 s 上 GPU 验证
5. **每次启动有 3–4 min 固定加载开销**：成批任务一次加载循环处理（给目录），不要一 job 一启动（478 × 4 min ≈ 32 h 无效开销）

### 2.3 派单与进程存活

三种拉起方式，按环境选一种（共同点：进程**不能挂在会被回收的会话作用域上**）：

```bash
# A. systemd-run —— 经 ssh 会话派生的长任务首选：会话重建 / 命令退出杀进程组都不影响
systemd-run --user --unit <UNIT_NAME> --collect --working-directory=<dir> \
  bash -c '<cmd> > <log> 2>&1 < /dev/null'

# B. setsid —— 沙箱内长任务；必须是独立语句，不要接在 && 链后面
setsid nohup <cmd> > <log> 2>&1 < /dev/null &
echo $! > <pidfile>

# C. 前台快返回 —— 本机 agent 沙箱：后台执行通道会丢 GPU，子进程继承前台环境才有 GPU
nohup <cmd> > <log> 2>&1 < /dev/null & echo $!
sleep 30 && nvidia-smi --query-compute-apps=pid,used_memory --format=csv    # 必须看到该 PID
```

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
- **绑卡**：派单前 survey 空闲卡（显存占用 <100 MiB），按 UUID 绑定；不要写死 GPU 编号（枚举波动、撞车）；
  每卡单进程 round-robin；两次 launch 之间等前一批占上显存（≥3 min），否则后一批被判"空闲卡"分到同一张卡 → 共卡 OOM
- **批量任务一次启动**：加载开销固定，见 §2.2
- **派单即留痕**：命令原文、PID / unit 名、启动时间、日志路径、输出根 → 写进项目 handoff 的本轮记录
- **启动后核实实例数或幂等锁**：通道里的 `pkill` 正则经转义会失灵（显示杀掉、实际活着）——用 `pgrep` 精确复核
  （不用 `-f`）

### 2.4 判活与判完成

```bash
kill -0 "$(cat <pidfile>)" && echo alive                       # 判活首选：PID 文件
for p in /proc/[0-9]*; do readlink "$p/exe" 2>/dev/null; done | grep -F '<exe_path>'   # 按可执行路径
nvidia-smi --query-compute-apps=pid,used_memory --format=csv  # 在 GPU 上的进程
find <out_root> -name '*_sample_*.cif' | wc -l                 # 判完成：逐 job 两件套
find <out_root> -name '*summary_confidence_sample_*.json' | wc -l
tail -n 5 <log>; ls <out_root>/ERR/ 2>/dev/null | tail          # 终结标记 + 失败目录
```

- **判活**不用 `pgrep -f`（自匹配当前 shell；一个战役内踩了四次）
- **判完成三件套**：
  1. 逐 job 产物实数（cif + summary 成对；目录数会被 docker 自动建的空目录虚高）
  2. 日志尾部出现终结标记（`.out` 的 STOP / Final、ALL_DONE 标志、队列退出）；**写入中的文件不算完成**
  3. 进程已退出且 `ERR/` 无新增
- **"Seed N completed" 在失败时照常打印**——真成功 = Results saved + 任务级 DONE + 输出文件可解析
  （崩溃会留空壳文件：存在 ≠ 有效）
- **退出码不作依据**：内核扩展失效崩溃时退出码仍为 0；`… | tee log` 会吞掉前段退出码（要取就紧跟 `${PIPESTATUS[0]}`）
- **对账一律 `find`**：glob 层级笔误（3 层 / 4 层）已三犯，文件完好却虚报 0
- **总量验收**：E1 矩阵对账——应跑 = 清单任务数 × 每 job seed 数，实跑 = `find` 计数，按 job 逐个对；E2 归属核验——
  文件名 / 任务名前缀属于本批清单（跨项目共用目录时邻项目产物会被算进来）
- **幂等跳过要带校验**：缓存 mtime ≥ 源终结文件 mtime 才跳过；改算法 / 续跑后失效所有层级缓存（2 次残缺缓存被永久复用）

### 2.5 保活、监控与让路

- 长战役：本机 keepalive + 远端 watchdog（crontab `*/5` + `@reboot`），**停滞阈值按冷启动校准**
  （3090 冷启动 + 25 seeds 首 cif >10 min，原阈值死循环错杀）；watchdog 只杀自家容器名
- **远端长任务自治**：拉起后不依赖本地连接（断流 110 min 不影响）；连接窗口短促时用幂等重试器抓窗口
- **守护模板四件**：真 SSH 探活（`echo` 验证回显）+ 幂等检查 + `pgrep` 防双跑 + 自动拉回
- **通道限速**：连续多次并发连接会打满远端 sshd（banner error / No existing session）——重试风暴后静置 ≥60 s 再单发
- **断网期别把通道失败当脚本 bug**："ALL RETRIES FAILED" 实为远端脚本根本没部署上——先查远端文件 / 日志
- **启动 GPU 任务前三步核对**：读 handoff 尾部 + 全机 `nvidia-smi` + `systemctl --user list-units`
  （跳过这三步曾超 6 卡约 19 分钟）
- **巡检快照**：每次记一行（时间 / 在跑 / 已完成 / 异常），下一轮先对上一轮；快照保鲜期 ≤ 1 巡检周期
- **让路必须有回执**：移交无回执 = 未移交；对方确认接手前自己不撤监控
- **多项目共存绝不 `docker ps -q | xargs docker kill`**

### 2.6 回传与验收

```bash
# 瘦身：精确清单（tar --exclude 的通配符跨 / 会误杀 seed 级 summary，已两次）
find <out_root> \( -name '*_sample_*.cif' -o -name '*summary_confidence_sample_*.json' \) > filelist.txt
ssh -i <DEPLOY_KEY_PATH> -p <REMOTE_PORT> <USER>@<REMOTE_HOST> \
  "tar -C <out_root> -cf - -T <remote_filelist> | zstd -3 -T0" > results.tar.zst
stat -c %s results.tar.zst && zstd -t results.tar.zst         # 字节数 + 完整性测试
```

- **瘦身**：只取需要的层，排除巨型中间文件（全 PAE 矩阵：151 候选 28 GB → 3.9 GB；`zstd -3 -T0` 3.48×）
- **中转慢就绕开**：内网推到中转节点 + 手动拉；GB 级先解决网络（SFTP 分块不可行）
- **收包必校验**：`stat` 字节数对得上、`gzip -t` / `zstd -t` 通过——半截残留（57.6 MB）曾被误认已拉回；
  嵌套打包要二次解压
- **解包后归属核验**：产物前缀属于本批（E2）；逐 job 计数对账（E1）
- **软链实体化**：指向远端的软链必须在本机同路径落实体，交付前 `ls -L`（250 个结构断链的教训）
- **回传完成的定义**：本地完整性校验通过 + 产物数对账通过，缺一不算

### 2.7 清理

```bash
ps -o pid,user,etime,cmd -p <PID>      # 先查身份：区分自家任务、外部任务、僵尸泄漏
kill <PID>                              # 精确 PID
docker ps --format '{{.Names}}' | grep '^<CONTAINER_PREFIX>_' | xargs -r docker kill   # 只杀自家
```

- **`pkill -f` 自匹配**（5 次以上）：pattern 与当前命令行文本重合 = 杀掉自己的会话；方括号只保护模式串本身，
  命令里其它位置出现靶字符串照样自杀——改按 PID
- **杀 GPU 进程前先查身份**：曾误杀外部 cryoSPARC 致其需重启
- **容器产物常是 root 属主**：合并 / 删除需 `sudo chown` / `sudo mv`；不要 `2>/dev/null` 吞权限错误（造成"全 FAIL 假象"）
- **半截输出 / 空壳目录 / 中断日志先清再重启**，重跑目录用 `_retry_` 不覆盖；传输残留与部署中间产物及时删并留清单
- 清理前确认产物已回传并通过 §2.6 验收；清理后记一行（清了什么 / 留了什么）

## 3. 高频坑速查

| 症状 | 根因 | 处置 |
|---|---|---|
| 进程 CPU 极高、`nvidia-smi` 无该进程、空 `ERR/`、数小时无结果 | 后台进程丢失 GPU 访问，torch 静默回退 CPU | 前台快返回拉起 + 30 s 验证上 GPU |
| 启动几分钟后进程无声消失、无 OOM 痕迹 | 会话作用域回收 / 沙箱延迟收割 | `systemd-run --user` 或 `setsid` |
| "已启动"但其实零进度 | 凭发射动作宣布完成 | 三验（进程 + 产物 + 日志） |
| 产物数对得上、内容却是别项目的 | 共用目录混入邻项目产物 | E1 对账 + E2 归属核验 |
| 退出码 0 但没有产物 | 崩溃被退出码 / 管道掩盖 | 只认产物实数；`PIPESTATUS` 紧跟管道 |
| 守候脚本不触发 / kill 后会话自己断了 | `pgrep -f` / `pkill -f` 自匹配 | PID 文件、`/proc/*/exe`、精确 PID |
| 回传解压失败 / 结果对不上 | 半截残留未校验；`--exclude` 误杀 | 字节数 + 完整性测试；精确清单 |
| 冒烟通过、全量结果异常 | 冒烟样本太小没暴露问题 | 真实尺寸 + 验证 cuda 可用 |
| 连接被拒 | 密钥 / 端口不对，不是主机重置 | 专用密钥 + 端口 + `IdentitiesOnly` |
| 多次重试后远端 sshd 拒连 | 并发连接打满 sshd | 静置 ≥60 s 再单发 |

完整排错索引（约 190 条，含引擎相关症状的指路）见 [references/troubleshooting.md](references/troubleshooting.md)。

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
├── dispatch.log         # 派单命令原文、PID / unit 名、启动时间、日志路径、输出根
├── smoke.md             # 冒烟记录：命令、速率、cuda 验证结果
├── verify.md            # 三验记录 + E1 矩阵对账 + E2 归属核验
└── transfer.md          # 回传清单：文件数、字节数、完整性测试、ls -L 结果
```

以上记录同时摘要点进项目 handoff 的对应轮次（跨会话的唯一真相源仍是 handoff）。

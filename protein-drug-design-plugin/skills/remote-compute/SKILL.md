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

## 2. 详细操作手册（按需加载）

S0 连接档案 → S1 上传 → S2 冒烟 → S3 派单 → S4 判活 → S5 判完成 → S6 回传验收 → S7 清理与让路的完整命令模板与验收细则已拆出至：
- **[`references/operations-playbook.md`](references/operations-playbook.md)**（执行各阶段命令前按需读取）
- **[`references/troubleshooting.md`](references/troubleshooting.md)**（按症状检索的完整排错索引）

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

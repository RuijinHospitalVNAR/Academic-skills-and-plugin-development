# 排错索引：症状 → 根因 → 处置 (Remote & Background Compute)

> 用法：先按**症状**在本页检索，再回到 [SKILL.md](../SKILL.md) 对应阶段看完整规则。
> 出处列的行号是 2026-12-11 的快照，handoff 追加后可能漂移——漂移了就按条目里的关键词在对应 handoff 里检索。
> 主机地址 / 端口 / 密钥 / 真实容器名一律占位：`<REMOTE_HOST>`、`<REMOTE_PORT>`、`<DEPLOY_KEY_PATH>`、
> `<CONTAINER_PREFIX>`、`<JOB_PREFIX>`；真实值在各项目 handoff。

出处缩写：GLP1R = `handoff-GLP1R-VHH-design.md` · gpcr = `handoff-gpcr.md`（MC4R） · Mol-1 = `handoff-Mol-1.md` ·
TNFR1 = `handoff-TNFR1-SDAbs-design.md` · RFD4 = `handoff-RFD4-Proteina.md` · vnar-feature = `handoff-vnar-feature.md` ·
HER3 = `handoff-her3-vhh.md` · ignar = `handoff-ignar.md` · collagen = `handoff-collagen.md` · MD = `handoff-sh3-hcg-md.md` ·
ZNF740 = `handoff-ZNF740_Zn.md` · VLPIM = `handoff-VLPIM.md` · vsig4 = `AF3_prediction/vsig4_T_B_260706/handoff-vsig4.md` ·
hy3 = `handoff-hy3-cd3e.md` · pdd = `handoff-pdd-plugin-dev.md`
> 「v0.9.26 复核」= 2026-12-12 对本技能示例的复测：用户独立复测 + 本地复现（合成引擎输出，脚本见 `scripts/`）；
> 证据类型标在各行的出处列。

## 0. 复现次数排行（铁律为什么是铁律）

| 规则 | 复现 | 出处 |
|---|---|---|
| `pkill -f` 自匹配（含"第三形态"：方括号只保护模式串本身） | **5 次以上** | ignar:781,861；GLP1R:904；TNFR1:556；RFD4:121 |
| `pgrep -f` 自匹配 → 守候脚本永不触发 / 误报占用 | **4 次以上** | RFD4:534,712,1085；HER3:46；ignar:861；Mol-1:101 |
| 裸 `nohup &` 被会话作用域 / 沙箱收割 | **4 次以上** | TNFR1:285（"第四次"）,401,516；RFD4:1379；collagen:37 |
| 对账用 glob、层级笔误（3 层 / 4 层）→ 虚报 0 | **三犯** | GLP1R:745 |
| `find \| wc -l` 总量验收 / 不做归属核验 | **三犯** | GLP1R:716-720 |
| 退出码 0 假成功（含 `tee` 吞退出码） | 2 次 | GLP1R:904；Mol-1:505-509 |
| "生成脚本 + 启动"合成一条命令 → 静默失败 | 2 次 | RFD4:130,156 |
| `cp` 失败短路跳过后续启动 | 2 次 | gpcr:989；Mol-1:290 |
| `tar --exclude` 通配符跨 `/` 误杀 seed 级 summary | 2 次 | TNFR1:58,173；hy3:66-67 |
| MSA 路径在远端 / 容器内不存在 → 卡死在线检索 | 2 次 | GLP1R:518,701；TNFR1:421；RFD4:603 |
| 改算法 / 续跑后缓存未失效 | 2 次 | MD:80-86,164-171 |

### 0b. v0.9.26 复核新增（2026-12-12）

| 发现 | 证据 | 落点 |
|---|---|---|
| 默认回传只收 cif + summary，缺 ipSAE 所需的 full_data PAE | 用户 5 seed 复测：`cache --requests` 拒登 5/5，补回 full_data 后 5/5 登记成功；本地 e2e 同样复现 | SKILL.md §2.2 必需产物清单、§2.6 `ipsae` 档 |
| `tar \| zstd` 管道吞掉 `tar` 的报错，`zstd -t` 仍为 0 | 用户复测 + 本地复现（清单含缺失文件：`pipe_rc=0`，包内成员比清单少）；绝对路径清单会把宿主机目录层级带进归档 | `scripts/pack_results.sh`、`scripts/recv_check.sh` |
| cif 与 summary 数量相等仍配错 seed | 用户验证：一个作业两个预期 seed，两类各 2 份，只有 1 对匹配；本地合成复现 | `scripts/accept_check.py` 逐项匹配 |
| 按容器名前缀 `docker kill` 范围过宽，且默认 SIGKILL | 用户审阅 + Docker 官方文档语义 | SKILL.md §2.7 |
| 30 s 上 GPU 与 3–4 min 冷启动矛盾；`systemd-run --user` 跨登出依赖 linger | 用户审阅；RFD4:604；systemd 语义（本机 `Linger=yes`，未做关闭实验 ⚠️） | SKILL.md §2.3 |
| 附带实测：`docker stop` 的 SIGTERM 只送到容器 PID 1 | 本机 Docker 29.1.3 七种入口写法对照 | SKILL.md §2.3、§2.7 |

### 0c. v0.9.27 复核新增（2026-12-12，用户合成批次复测）

| 发现 | 证据 | 落点 |
|---|---|---|
| 文件在、哈希一致，下游仍不可用：空 CIF 过验收后结构解析失败；与结构不匹配的 2×2 PAE 方阵过验收后 ipSAE 报错 | 用户合成批次复测；本地复现（`selftest_rc.py` A 组「结构不可用」「PAE 维度不符」） | `accept_check.py` 实际解析结构（复用核心 geometry 入口）+ PAE 维度 vs 结构 token 数；验收全绿才允许清理远端原件 |
| 一份物理结果被两个协议重复认领（同名同 seed 的 s05 + s1 行，包里只有一份，仍报 2/2） | 用户合成批次复测；本地复现（A 组「归属冲突」） | `accept_check.py` 每份结果只认领一次，其余行报「归属冲突」并列出认领方；冲突未解决不登记不清理 |
| 收包不核对清单与哈希覆盖：文件在 `filelist.txt` 里但没有哈希行，`.part` 仍被转正 | 用户合成归档验证；本地复现（B 组覆盖核对） | `recv_check.sh` 转正前三方核对：清单 ↔ 哈希清单 ↔ 解包产物（缺哈希行 / 多哈希行 / 夹带 / 软链都拦） |
| 软链问题拖到收包端才暴露：源端 CIF 是软链、目标没随包，解包后 SHA-256 失败 | 用户合成批次复测；本地复现（B 组软链两例） | `pack_results.sh` 清单里的软链一律 `tar -h` 按实体入包；悬空软链明确报错（退出码 6） |

### 0d. v0.9.29 复核新增（2026-12-14，用户复查 §4：远端验收边界仍可复现）

| 发现 | 证据 | 落点 |
|---|---|---|
| 空评估清单配非空结果 → 0/0 通过 | 用户合成数据复测；本地复现（selftest_rc A8） | `accept_check.py` 空清单 = 输入错误（退出码 2）；全部 `reused=True` 的非空清单才通过并注明「无新结果可验」，夹带照拦 |
| 同目录混入同编号 CIF → 验收选到其他作业的文件 | 用户复测；本地复现（核心 selftest [6d] 三例 + selftest_rc B3b） | 核心 `scan_records` 只认文件名前缀 = 本作业名的 CIF，对不出唯一一份留空；`pack_results.sh` 配对核对同规则 |
| 错链 / 原子数组截短 → 验收通过、下游读取失败 | 用户复测；本地复现（A9 / A10） | `accept_check.py` 核对体系声明的链全部在、`atom_plddt` 长度 = 结构原子数 |
| 打包档位未传递到验收 → 没人要求 PAE 时错维度默认通过 | 用户复测；本地复现（A11） | `--need <need>` 透传档位；维度 / 原子数组核对只要带了 full_data 就查；`checks` 逐项列执行 / 跳过 |

### 0e. v0.9.31 复核新增（2026-12-14，用户复查 §1–§2）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 同前缀的另一套文件可被登记给原作业：目录 J 里一套 `J_rerun_*` → 验收 5/5、登记 5、复用 5、打标 PASS | 用户 4 例 + 2 例；本地复现（`repro_p1b.py` 全部吻合） | 核心 `scan_records` 交叉核对目录 / summary 作业名，错配不认领并记两边名字；CIF 只认精确 `<job>_sample_<n>.cif`、样本编号取末尾；`pack_results.sh` 源端拦（退出码 7）；登记 / 打标 / 几何 / 校准一律跳过 |
| P1 结构置信度字段损坏仍进可复用缓存：`atom_plddt` 写成字符串 → 验收 5/5、登记复用各 5，到 label 才 INCOMPLETE | 用户复测；本地复现（selftest_rc A13） | 核心 `identity.full_data_problem` 共享校验（方阵 + atom_plddt 类型）；只要配对了 full_data 就必须有效，文件在却损坏一律拒绝登记；验收与登记共用 |
| P2 S1 策略没写进 CSV：三次 CLI 汇总正确、三个 CSV 的 SHA-256 完全相同 | 用户复测；本地复现（selftest [9] f3b） | CSV 增 `s1_ipsae_veto_policy` / `s1_ipsae_vetoed`（逐行按策略算，未评估留空）/ `manifest_verified`；读回可复现否决与新增淘汰计数；YAML 裸 `off` 按 off 处理、`true` 报错 |
| P2 清单 `reused` 为字符串 `"false"` → 空目录报「全部复用」通过 | 用户复测；本地复现（A14） | 类型校验，格式错误退出 2 |
| P2 清单体系未在场景声明 → 链校验被静默跳过 | 用户复测；本地复现（A14） | 未知体系 = 输入错误（退出 2） |
| P2 `--need ipsae --summary-only` 同时被接受 | 用户复测；本地复现（A6） | 冲突选项一律拒绝（退出 2） |
| P2 回执把维度 / 原子数组同时列在已执行与已跳过；全部复用也列结构解析 | 用户复测；本地复现（A16） | 回执逐项列「适用 / 执行 / 通过 / 跳过」，零条可验时明确显示；`pack_results.sh` 写 `.ship/need.txt` 供验收自动采用 |

### 0f. v0.9.32 复核新增（2026-12-14，用户复查 §1–§4）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 归档档位与旧开关冲突仍能跳过结构检查：归档 `ipsae` + `--summary-only` → 退出 0、5/5 通过；归档 `struct` + `--need struct --summary-only` → 退出 0 | 用户 4 例（另 2 例已正确）；本地复现（selftest_rc A17 六组合） | 档位解析重排为「先读 `.ship/need.txt` → 显式 `--need` 与归档不一致即退出 2 → 定最终档位 → 再统一处理旧参数与冲突」；`final_need ∈ {struct, ipsae}` 配 `--summary-only`、`final_need == summary` 配 `--require-pae` 一律退出 2；无档位文件的历史包保留原合法用法 |
| P1 标准布局目录缺带编号 CIF 时本地扫描认领别家结构：只放 `other.cif` → 打包退出 4（正确），但直接验收 5/5、登记 5 条且结构指向 `other.cif`、复用 5、打标 PASS | 用户 1 例；本地复现（核心 selftest [6d] ⑥–⑨ 四例） | 标准布局（mol1 / opendde 且无 `path_regex`）下唯一合法的 CIF 是 `<job>_sample_<n>.cif`，目录里没有带编号结构即 `struct = None`（缺结构），不再走「单样本目录」回退取排序首个；AF3 单样本目录与显式自定义布局保持原规则 |
| P2 升级前的异常缓存仍占满本轮计划：v0.9.31 缓存 + v0.9.32 调度 / 打标 → 复用 5、新提交 0、打标 INCOMPLETE | 用户 2 类（作业名错配、字符串 `atom_plddt`）；本地复现（核心 selftest [6d] ⑪） | 新增只读体检 `identity.audit_cache(paths)`（逐条报 `{cache, line, job_name, seed, result_path, reason}`：文件缺失 / 哈希不符 / summary 作业名错配 / `pae_path` 无效 / `structure_path` 不在）；`scheduling.plan` 在 `load_cache` 后调用，只隔离坏记录（其余照常复用），`info["cache_audit"]` 列出受影响 seed，CLI schedule 打印 ⚠️ |
| P2 `atom_plddt` 漏查 ±inf：`1e999` 读成 inf → 5/5 验收、登记复用、打标 PASS | 用户 1 例；本地复现（核心 selftest [6d] ⑩ / selftest_rc A19） | `full_data_problem` 统一有限数值校验（非数字 / NaN / ±inf 一律拒绝），`atom_plddt` 与 PAE 同口径 |
| P2 检查计数把上游缺失算成通过：缺全部结果的行仍显示结构存在 / 必需 PAE 各 1/1 通过；维度与原子数组互斥分支只报其一 | 用户 2 例；本地复现（selftest_rc A18） | 计数取实际执行处（`n_rec_rows` / `n_pae_need_seen` / `n_struct_seen` / `n_dim_seen` / `n_atoms_seen` / `n_fd_seen`），上游缺失记 `not_executed`；维度与原子数组改为两个独立判断；文本回执五列「适用 / 执行 / 通过 / 未执行 / 跳过」 |
| P2 清单显式合法 `assembly` 下不存在的 `protocol` 仍通过；未知 `engine_key` 抛未捕获异常 | 用户 2 例；本地复现（selftest_rc A14 体系 / 协议 / 引擎三例） | 每行核对「引擎 / 协议 / 体系都在场景声明」且「协议声明的引擎包含该行 `engine_key`」，否则退出 2 并带 `<清单路径>:<行号>` |
| P3 `gates` 或 `gates.s1` 误写成字符串 → validate 抛 AttributeError | 用户 1 例；本地复现（核心 selftest [6d] ⑫） | `scenario.validate()` 先确认两级节点都是映射再做 `off` 归一，类型不对时按 `ScenarioError` 报清楚 |
| P3 远端 SKILL.md 与排错表仍引用旧字段 `checks_executed / checks_skipped` | 用户核对文档与 JSON | 全部改为 `checks`（每项 `{name, applicable, executed, passed, not_executed, skipped, skip_reason}`），并注明旧字段的迁移方式 |

### 0g. v0.9.33 复核新增（2026-12-14，用户复查 §1–§4）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 补跑尚未返回，已隔离的旧文件仍能产生预筛信号：补跑沿用旧作业名与 seed，扫描范围覆盖新旧目录时旧文件被新提交行按作业名 + seed 认领（补跑前 5/5 PASS、S1 两列 True/True；补跑后新旧两条按同 seed 取中位 0.525 → REVIEW） | 用户 4 行对照表 + 几何交叉核对；本地复现（`/tmp/rc_verify/repro_p134.py` §1，核心 selftest [6d] ⑬） | 补跑作业名追加运行标识 `--r<6 位>`（由缓存文件 + 行号 + 结果路径 + 登记哈希决定，重跑 plan 不改名；输入指纹不含作业名），清单行带 `superseded` / `resubmit_tag`；打标与几何共用 `claim_scan_record`，被隔离路径先于一切认领排除（`superseded`）；归属不到的隔离记录 → 本轮全部新提交保守带标识；回归要求：补跑前两种范围都 PENDING、补跑后都只纳入 5 条有效读数，合法的多次独立复跑照常保留 |
| P1 同一作业的体系声明冲突，验收与打标受输入顺序影响：协议三元、清单错填已声明的二元 → 5/5 通过；同键先三元后二元 5/5、对调 0/5；打标取第一行体系（s05=PASS、s1_ipsae 空） | 用户 4 行验收表 + 打标复测；本地复现（`repro_p134.py` §2，selftest_rc A20、核心 [6d] ⑭） | 协议声明固定体系时清单只能省略（继承）或填同一个，显式填另一个已声明体系 → 退出 2 带 `<清单>:<行号>`；同一 (引擎, 协议, 作业, seed) 多行体系或指纹不同 → 退出 2 列出冲突行；核心 `load_request_map(paths, scn=…)` 同一口径（不再「主字段取第一行」）；结论与行顺序、多份清单传入顺序无关 |
| P2 旧缓存隔离还需要覆盖升级与异常文件：v0.9.32 登记的无编号 `other.cif`、登记后改动 PAE / CIF 内容仍复用 5；移除 / 修改 summary 或追加损坏 JSONL 行时调度在进入体检前已退出 | 用户 7 行对照表；本地复现（核心 [6d] ⑪⑮） | 加载与体检合并为**一趟扫描**，问题分 `recoverable`（缺失 / 格式损坏 / 作业名错配 / 原料缺失 · 哈希变化 · 无效 · 不是当前布局会认领的文件 → 只隔离一条、产生部分计划）与 `fatal`（来源冲突 / summary 内容变化 / 缓存读不到 → 整批中止）；给了引擎配置时按当前布局重新解析登记的结构与 full_data；已登记哈希变化尽早报告、不自动接受；`plan.json` 的 `cache_audit` 保留缓存文件名 / 行号 / 结果路径 / kind |
| P3 回执计数：缺整份结果时结构解析项显示「适用 1 / 执行 0 / 未执行 0」；坏 CIF 时 PAE 维度项显示「适用 0 / 未执行 1」 | 用户复测；本地复现（selftest_rc A21） | 统一口径 `applicable = executed + not_executed`（skipped 单列政策上不适用范围的行），计数取实际执行处；各项 JSON 字段一致；脚本内自检断言 |
| P3 CSV 说明：核心文档提到的 `n_unconfirmed` 是内部变量、CSV 表头未导出 | 用户核对文档与表头 | `n_unconfirmed` 进导出表（`reason` 文本照旧保留）；文档同步更新 |

### 0h. v0.9.34 复核新增（2026-12-14，用户复查 §1–§4）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 重复缓存先去重、后校验，正常升级也受顺序影响：同一 summary 的两份登记（旧无原料 / 新有原料）换 `--cache` 顺序 → 旧在前 5 个 seed 提示补原料、INCOMPLETE；完整在前 OK/PASS；单 JSONL 内换行序同样翻转。同一路径改写后重新登记：summary 变化旧在前 fatal、新在前无告警复用 5；full_data / CIF 变化旧在前隔离 1 复用 4 补跑 1、新在前复用 5 | 用户 A / B 两组对照表；本地复现（`/tmp/rc_verify/repro_p135.py` §1，核心 selftest [6e]） | `identity._scan_cache` 改为**先按规范化路径收集全部来源、再逐条校验、最后才决定复用**（相同文件的哈希只算一次）：同路径多指纹或任一有效登记的 summary 哈希与现文件矛盾 → 两种顺序都中止并报来源文件与行号；登记信息相容时优先采用已通过核验且配套文件齐全的一条、只计一次；配套文件登记冲突（同一 summary 的同一种配套文件登记了不同路径 / 哈希）→ 保守隔离该路径并保留审计记录；不同路径的独立重复测量保留。回归断言体检结论 / 复用数 / 补跑数 / `ipsae_rerun_seeds` / 打标结果在四种顺序下一致 |
| P1 新提交与历史复用指向同一作业时清单顺序仍能改变标签：A→B 5 seed / 10 读数 / 0.50 / REVIEW / False；B→A 5 / 5 / 0.90 / PASS / True；拼成单文件换组序同样复现；两种顺序验收都 5/5 | 用户对照表；本地复现（`repro_p135.py` §2，核心 [6e]、selftest_rc A22） | 同一 `(引擎, 协议, 作业, seed)` 同时出现「本轮新提交」与「历史复用」两种身份 → **三个入口统一拒绝**（验收退出 2、打标 / 几何抛错）并列出冲突行，提示改用覆盖本轮新提交与历史复用项的最新完整 `evaluation.jsonl`；指纹一条有一条无同样拒绝；不同协议、不同 seed 与多条合法复用登记（指纹一致）照常合并 |
| P2 旧任务被替代后几何仍把它算作缺失：同时给首轮与补跑轮清单 → 几何 5 有效 / 1 缺失、0.833、PENDING | 用户对照表；本地复现（核心 [6e]） | 补跑行 `superseded` 点名的 `(引擎, 协议, 作业名, seed)` 整体从清单移除（`labeling.superseded_keys`）：不计入预期集合、不合成缺失记录、不按登记路径读取；作业名精确匹配，同 seed 的合法独立复跑不受影响。合并首轮与复用轮清单本身按上一条拒绝并给出清晰提示 |
| P2 异常登记漏检：`result_sha256` 为 null / 空串仍复用 5；只改缓存 `iptm` 调度中位 0.10、打标 0.90；`seed=null` / 缺 `job_name` 抛 TypeError / KeyError；`format_version=null`、`result_path=null`、`fingerprint=[]` 让只读体检抛 TypeError；同键一条有指纹一条缺指纹时验收退出 0、打标与几何拒绝 | 用户 6 行对照表；本地复现（`repro_p135.py` §4，核心 [6e]、selftest_rc A22） | 登记哈希必须非空且为 64 位十六进制（**空哈希不得跳过核验**，无法核验即隔离）；缓存 `iptm` 必须与已核验的 summary 实际读数一致；必需字段与类型异常一律转成带文件名与行号的诊断（坏行进入隔离逻辑，不再抛异常）；指纹有无混用在三个入口统一拒绝 |

### 0i. v0.9.35 复核新增（2026-12-15，用户复查 §1–§4）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 同一输入改用不同候选 ID，合并顺序会改变筛选结论：两份清单共享的历史作业（均为复用、指纹与结果路径相同、候选 ID 不同）——A→B 时 A 5/5 / 0.90 / PASS、B 2/2；B→A 时 A 2/2 / 0.10 / DROP、B 5/5；几何有效记录数同样互换，预期数也从 5 缩为 2 | 用户对照表 + 单文件换行序 / 候选表换序对照；本地复现（`/tmp/rc_verify/repro_p136.py` §1，核心 selftest [6f]、selftest_rc A23） | `load_request_map`：同一 `(引擎, 协议, 作业名, seed)` 出现不同候选 ID 即拒绝并列出冲突 ID、文件名与行号（不再「保留首行 ID」）；`accept_check` 与核心共用同一套清单校验 → 三个入口一致；如需合并别名须显式记录代表 ID 与别名 |
| P1 配套文件的冲突会掩盖 summary 哈希冲突：summary + full_data / summary + CIF / 三者同时改写时退出 0、复用 4、补跑 1（应中止） | 用户 5 行对照表；本地复现（`repro_p136.py` §2，核心 [6f]） | `_scan_cache` 拆出 `_summary_problem`：**同路径所有有效登记的 summary 哈希先核对、配套文件问题后处理**，按最高严重程度决定是否中止；三种组合改写在两种缓存顺序下都 `fatal` 并能追溯到缓存文件与行号；仅配套文件变化仍局部恢复 |
| P2 同一份补跑清单在验收和评估端的预期数不同：被替代的旧作业单行 + 最新完整清单 → 验收 1/2 退出 1（打标 / 几何均 5 条有效、缺 0） | 用户 3 行对照表；本地复现（selftest_rc A23） | 验收端改用核心 `labeling.load_request_map`（同键冲突核对 + `superseded` 替代关系）：被替代的旧作业从预期集合移除，补跑返回前 0/1、返回后 1/1；旧文件若随包出现按额外结果处理（不要为消除误报把已废弃的旧文件重新打包） |
| P2 损坏缓存的专项测试：配套文件登记有路径但缺有效哈希（空串 / null → 体检 0 项、复用 5、打标把 5 份已变更文件计入；删除键 → 调度 KeyError）；登记 seed 与实际路径不一致（体检 0 项、打标已 PASS）；`engine_key=[]` / `pae_path=5` / `pae_sha256=[]` 让体检抛 TypeError；调度对已判坏的 `seed` 再调用 `int()` | 用户 6 行 + 2 组对照；本地复现（`repro_p136.py` §4，核心 [6f]） | 声明了配套文件路径就必须带有效哈希（缺失 / 格式非法即隔离，打标侧 `reused_assets` 同样不认）；布局解析后核对登记的作业名与 seed，不一致按归属不明隔离并标 `untrusted_identity`（调度不得用不可信的 seed 分配补跑身份）；可选字段类型在归组与路径处理**之前**统一校验，坏行转成带文件名与行号的诊断 |

### 0j. v0.9.36 复核新增（2026-12-15，用户复查 §1–§3）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 补跑按作业名整组移除，吞掉另一候选的有效读数：A/B 共享前 2 个历史作业名 → B 单独 5/5、5 条读数、0.10、DROP；联合计划补跑 2 个重名 A 后 B 变 3/3、0.90、PASS、验收 True/True、几何缺 0；5 个全重名时 B 整行消失。同一输入同 seed 两条有效路径（独立复跑）也被一并删掉（5/5、0.10、DROP → 其余 2 条大读数丢失） | 用户 5 组对照表；本地复现（`/tmp/rc_verify/repro_p137.py` §1，核心 selftest [6g]）；v0.9.36 对照复现 N=2 B 3/3 0.90 PASS、N=5 KeyError 'B' | `superseded` 条目保存 `fingerprint` / `base_fingerprint`；`load_request_map` 按记录判断替代（不同输入不可互替、同输入不同路径的独立复跑保留、无路径旧行须输入指纹 / 引擎 / 协议 / 作业名 / seed 均可核实，资料不足拒绝含糊合并）；移除后重建分组并核对预期 seed 集合未被缩小（缺 seed 抛错并提示重新 `schedule`）。回归含 0 / 2 / 5 历史重名与同输入不同有效路径，断言 B 与单独评估一致 |
| P2 同一路径完整登记与缺哈希登记合并抛 `TypeError`：配对登记一条有有效哈希、另一条 `pae_sha256` 缺失 / null / 空串 → 两种缓存顺序与两种行顺序都在 `sorted(regs)` 混排 str 与 None 时失败；summary 哈希矛盾仍能中止 | 用户对照表；本地复现（`repro_p137.py` §2，核心 [6g]） | `_hash_state(row, key)` 区分缺键 / null / 空串 / 格式非法 / 有效哈希；配套文件冲突集合用字符串三元组格式化（不再比较不同类型）；缺失哈希不参与评估，无关有效记录保留；summary 的 `fatal` 仍优先处理并中止 |
| P2 身份未核实，异常文件可填补跑结果：真实 seed 1000 登记改成 1001 且缺 `pae_sha256`（或再改缓存 ipTM）/ 同错误但 `engine_key` 缺失或为未知引擎 → 补跑返回前 `label` 只扫空新目录 PENDING 4 条，扫共同父目录 OK / PASS 5 条、geometry 4/5；补跑标识 0 | 用户对照表；本地复现（`repro_p137.py` §3，核心 [6g]、selftest_rc A24） | `_row_problem` 收集式返回，身份核对与文件可用性分开：`iptm` / 配套文件异常不再提前返回，任一异常都执行布局核对；`engine_key` 缺失 / 未知给出明确诊断并按不可信隔离；异常路径写入 `superseded` 供打标 / 几何排除；补跑返回前两种扫描范围（验收回执 `n_new=1, n_ok=0`）均 PENDING（0/1），补齐后 5/5 PASS、1/1、几何 PASS |

### 0k. v0.9.37 复核新增（2026-12-16，用户复查 §1–§4）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 一条缓存同时有错误 seed 和非法字段类型（`pae_sha256=null` / `iptm` 字符串 / `engine_key=[]`），扫描范围含旧结果：无新回传，验收仍 1/1，打标 5/5 PASS、几何 5/5 缺 0。单项错误（仅 seed 错位 / 仅 null / 错位 + 删键）都有补跑标识且 PENDING 4/5，唯独「错位 + null」无标识 | 用户对照表；用户回归脚本 `test_01_pending`（v0.9.37 失败 1/8）；核心 selftest [6h] ① 六种变体；selftest_rc A24 四种变体 | `_read_cache_rows` 结构损坏 / 类型异常早退分支带 `untrusted_identity=True, identity_verified=False`；`_row_problem` 返回正面核实标记 `identity_verified`（布局核对作业名与 seed 一致才 True）；调度器只凭它按 seed 归属，其余按输入指纹隔离并写 `superseded`。补跑前两种扫描范围 label/geometry PENDING 4/5、accept 0/1；补齐后 5/5、1/1 |
| P2 同一路径有完整登记与损坏副本（`seed=null`），同输入另有 seed 要提交：新作业已全部收齐，打标 / 几何仍 4/5（甲乙两种顺序一致） | 用户对照表；`test_03_overlap`（v0.9.37 失败 2/3）；核心 [6h] ② | `_judge_copies_of_verified`：对同一规范化路径的全部来源一次判定——已核验登记的来源 / 布局 / 哈希齐全且坏副本无相矛盾的有效证据 → `duplicate_of_verified=True`，只隔离坏副本；指纹 / summary 哈希格式有效却不同 → `fatal` 来源冲突中止；调度器跳过坏副本，写计划前核对复用路径 ∩ 隔离路径 = ∅ |
| P2 旧提交 + 补跑 + 同名独立复跑三份清单合并：验收 1/2 退出 1（两种顺序），核心打标 5/5、6 读数 | 用户对照表；`test_02_manifest_union`（v0.9.37 失败 2/5）；核心 [6h] ③；selftest_rc A25 五种顺序 × 两种扫描范围 | `accept_check.py` 按来源文件 + 行号 + 复用身份回选 `load_request_map` 实际保留的每一行（`pae_required` / `pae_run_flag` 原样保留），不再按四元组回选原始行 |
| P3 文档写 `accept_check.py --need 1`：参数错误退出 2（`--need` 只接受 summary / struct / ipsae 打包档位） | 用户本地执行；五处文档 | 统一改为「验收回执 `n_new=1, n_ok=0`、退出 1；`--need` 是打包档位」（README 中英 / 核心 README / SKILL / 本表） |

### 0l. v0.9.38 复核新增（2026-12-16，用户复查 §二–§六）

| 发现 | 证据 | 落点 |
|---|---|---|
| P1 同一文件登记多个链接路径（软链接目录 / 硬链接）：实际 10 份读数，计划复用 / 打标 / 几何都 15，中位 0.475 → 0.900，DROP → PASS；独立同值的 H2 + L 仍 15 | 用户对照表 + 回归脚本 `test_01_aliases`（v0.9.38 失败 3/6）；核心 selftest [6i] ① | `identity.file_key`（读取期间 `(设备号, inode)`，不可读退回规范化路径）统一用于缓存分组、配套登记归并、复用路径索引、`superseded` 排除集合、打标 / 几何 `seen_paths`；别名只算一份，独立重复保留 |
| P1 一条缓存的基础指纹错配（`base_fingerprint` 换成 B 的、指纹 / 作业名 / 路径仍是 A 的）：只评估 B 时 0 新提交、OK / PASS 5/5、审计 0 条；与 A 原记录并存时结论随缓存顺序翻转 | 用户对照表 + `test_02_identity`（v0.9.38 失败 3/6）；核心 [6i] ② | 第一道：同一物理结果全部来源之间输入指纹与基础指纹都须一致，矛盾在择优前 fatal（来源行）；第二道：`fingerprints_for_seeds` 用当前输入逐 seed 重算（输入只规范化一次），不一致记录隔离进 `cache_audit` 并补跑（带运行标识 + superseded 指向原路径） |
| P2 复用 `--out`：清单被覆盖，目录内仍有 5 个旧输入（清单 0 份 / 目录 5 份） | 用户对照表 + `test_04_job_directory`（3/4）；核心 [6i] ④ | 输入写入延后到检查之后：作业目录里不在本轮清单内的 `*.json` 直接拒绝并说明位置（保留历史、不自动清空）；新目录 / 幂等重跑照常 |
| P2 `result_path` 为数字 / 数组 / 对象：调度成功产生补跑，验收 1/1 后 label / geometry 在 `os.path.expanduser` 抛 TypeError | 用户对照表 + `test_03_bad_path`（3/4）；核心 [6i] ③ | 坏值只留在 `cache_audit`（原值 + 行号），不进 `isolated_by_base` / `superseded`；`superseded_paths` 只收合法字符串；`load_request_map` 对清单行 `result_path` / `pae_path` / `structure_path` 非字符串给带行号诊断；`_abs_or_none` 类型守卫 |
| P3 坏副本 `fingerprint` / `base_fingerprint` 设为 `truncated` 整批中止，而 `result_sha256` 同值只隔离副本，与新文档说明不符 | 用户对照表 + `test_05_invalid_digest`（2/3）；核心 [6i] ⑤ | 有效格式统一为 64 位十六进制：读取时两个指纹格式非法按类型异常隔离；`_judge_copies_of_verified` 只把 `_sha_ok` 的值当证据，有效且不同仍 fatal；核心 README 同步说明 |

### 0m. 一次 binder 战役 P3–P6（2026-12-10 → 12-26）新增：执行层坑位

| 症状 | 根因 | 处置 | 证据 |
|---|---|---|---|
| 一个 worker 拿到整串卡号（`GPU0,GPU1,...` 当成一个值） | 全局 `IFS=$'\n'` 后 `for card in $(echo "$CARDS" | tr ',' ' ')` 不按空格分词 | 不要改全局 IFS；`mapfile -t JOBS` 读行 + `CARDS_ARR=(${CARDS//,/ })` 拆卡号；启动后先 `nvidia-smi` 核对每进程所在卡 | MC4R VHH S3.5 放量 |
| 一条启动命令被执行 3 次 → 2 套容器并发写 + 1 套 OOM | 远端 shell 重连重试时把含**内联 `sleep`** 的命令整段重放 | 非幂等命令：脚本先落地远端、`rssh raw` 单发、命令内不写 `sleep`；启动后立即 `ps` 核对进程数（见 §0a/0b 的重试风暴条目） | 复评 g1 收尾分摊 |
| `sudo -S -v` 被拒 / 「sudo 验证成功」其实是缓存假阳性 | 机器的 sudo 形式不同（`echo pw \| sudo -S sh -c`）；此前成功来自 sudo 缓存 | 换机逐项复核坑位 checklist；验证一律先 `sudo -k` 再试；**sudo 密码以该机账号为准，不要按其他机器的规则推导** | 103 / 62 部署 |
| `rssh` heredoc 不可靠、文件"传了"但没有 | heredoc 经远端 shell 二次解析；大目录漏传（引擎 data 3.3G / 公共数据 617M） | 用 `raw` 单发 + 落地脚本；传输后按清单核对文件数与大小；docker 挂载会**自动建出 root 目录**（误以为已就位） | 62 接入 |
| GPU 100% 但 0 个 summary、MSA 静默回退线上队列 | MSA 包未传 / 路径改漏（`mc4r_unpaired_1` ≠ `mc4r_unpaired_12289` 的文件名截断笔误）；对齐工具缺失时才触发搜索 | 冒烟必须核对 summary 落盘与 MSA 命中数；路径用 glob 补全核对，不手抄；`mol pred` 模板模式需 kalign + hmmer 在 PATH | 103 首启 |
| 引擎输出双层嵌套 `<name>/<name>/seed_*` | runner `mol pred -o <dir>/<name>` 再由调用方拼 `<name>` | 判读 / 登记脚本按 seed 去重并兼容双层；核心登记走场景 `engines.*.results` 布局声明，不靠猜 | S3.5 判读 |
| 验收 / 登记报「全部缺失」，文件明明在解包目录里 | 归档里带了绝对路径（`tar -T` 清单是绝对路径）→ 解包根下嵌套出整条 tmp 路径，且其中含隐藏目录（如 TMPDIR=`/run/user/x/.abc`）——Python glob 的 `**` 不进入以 `.` 开头的目录 | 打包一律用相对路径（`pack_results.sh` 默认；`find` 清单在源目录内生成）；解包根下应直接是 `primary_out/`；验收前 `find <root> -name '*summary_confidence*' \| wc -l` 核对数量 | selftest_rc [C] 旧包用例（2026-12-30 复现） |
| 泊松式「进程消失 / 退出码 0 但无产物」 | 被宿主 oomd 杀（与他人作业争内存） | 看宿主 `dmesg`/oomd 日志；迁机或错峰；完成判定认产物实数不认退出码 | 本地复评 1486/8425 |

## A. 连接与环境

| 症状 | 根因 | 处置 | 出处 | 复现 |
|---|---|---|---|---|
| ssh publickey 拒绝与超时交替 | 默认密钥 / 端口不对，被误判为"主机重置" | `<DEPLOY_KEY_PATH>` + `-p <REMOTE_PORT>` + `IdentitiesOnly=yes`；连接问题 ≠ 部署问题 | GLP1R:544-547,555；gpcr:181 | 误判 1 次，空转约 2 天 |
| 断言"某机没装引擎" | 只搜了自己目录浅层；`find` 超时 ≠ 不存在 | 覆盖各数据盘 + `/opt` + 各用户 home + conda env，`sudo -u <owner>` 实测 import | Mol-1:413-418 | 1 次（六机全有） |
| 本机直传大文件卡死 | 本机 → 远端中转仅 KB/s | 在 `<REMOTE_HOST>` 构建 / 拉取，再内网 rsync 或 docker push | Mol-1:204,208 | 成功经验 |
| `Error 804` / GPU 0% / Triton 找不到 libcuda | 各机 GPU 注入方式不同（`--gpus device=<UUID>`、裸 runc bind mount、`LD_PRELOAD`、`TRITON_LIBCUDA_PATH`） | 逐机 wrapper 固化，禁止照搬；参数细节见 structure-prediction-analysis §2.4 | Mol-1:210-220；vnar-feature:1623 | 多台 |
| `nvidia-smi` 整体报错 | 一张坏卡（Xid79）拖垮 NVML | wrapper 硬拦该卡、survey 排除；避开该机 / 卡 | Mol-1:215-218,353；GLP1R:671；HER3:135 | |
| `tar` 满屏 future timestamp 警告 | 远端时钟偏慢 20–25 min | 无害；以远端 `date` 对账 | GLP1R:729；TNFR1:435；HER3:133 | |
| yum 全 404；移动盘挂不上 | CentOS 7 EOL；exFAT 需 FUSE | repo 切 vault / epel-archive；本地取源码 sftp 上传编译 | ignar:344-354；Mol-1:246 | |
| 跨机 ipTM 漂移，被归因为硬件差异 | 各机出网策略不同 → 同批 MSA 输入不一致 | 批次显式统一 MSA 条件（全关在线检索或全给 a3m） | Mol-1:343-344,483；HER3:25 | 1 次重大归因错误 |
| 同组结果不可比 | 权重 / 镜像版本不同（3.0.0/10 循环 vs 3.0.1/3 循环） | 先核 md5；同组比较同机同版本成批 | RFD4:1030-1041；Mol-1:374-396 | |
| 旧脚本按编号绑卡失效 → No visible GPU devices | GPU 枚举波动 / UUID 轮转 | 启动前 `nvidia-smi -L` 核实，按 UUID 绑定 | gpcr:5；vsig4:29；vnar-feature:1531 | |
| 启动后才发现超了 6 卡（约 19 分钟） | 启动前没做三步核对 | handoff 尾部 + 全机 `nvidia-smi` + `systemctl --user list-units` | RFD4:1464 | |

## B. 传输

| 症状 | 根因 | 处置 | 出处 | 复现 |
|---|---|---|---|---|
| 压缩包只到一部分（26.4 MB → 9.8 MB）；2 MB 包连断 3 次 | 链路差、无校验 | 压缩 + md5 + `split -b 256k` 逐块 put + 远端 `cat` + 整体 md5 | RFD4:1027,1082-1083 | 多次 |
| 二进制文件传到远端是 0 字节（连续两次） | rssh / paramiko 通道损坏二进制 | `gzip \| base64` 文本通道，>3 MB 用 head/tail 分块 | ignar:461 | |
| 回传包巨大 | 带了全 PAE / full_data | 按**必需产物清单**收：只做 ipTM 汇总用 `summary` 档；做 ipSAE 必须带 full_data（`ipsae` 档）；`zstd -3 -T0`（3.48×；28 GB → 3.9 GB） | gpcr:708；vnar-feature:1699-1703 | 成功经验 |
| `zstd -t` 通过、字节数正常，解包后却缺文件 | 清单含缺失文件时 `tar` 报错，但 `tar \| zstd` 管道退出码取的是 `zstd` 的 0 | 远端 `set -o pipefail`；清单内文件先过 `sha256sum`，本地 `recv_check.sh` 逐项 `sha256sum -c` | v0.9.26 复核（用户复测 + 本地复现） | 2 次复现 |
| 解包后多出宿主机的目录层级 | 清单用绝对路径生成 | 在输出根内 `cd` 后生成相对清单（`pack_results.sh`） | v0.9.26 复核（本地复现） | |
| `cache --requests` 拒登全部 5 份结果 | 回传只收 cif + summary，没带 full_data PAE（PAE 政策 / ipSAE 原料） | 派单前定必需产物清单；远端有 full_data 就用 `ipsae` 档重传；没有只能带 `pae_run_flag` 重跑——已有结果无法事后补算 | v0.9.26 复核（用户 5/5；本地 e2e 复现） | |
| 收包转正后发现有文件没被校验过 | 文件在 `filelist.txt` 里但哈希清单缺它的记录——`sha256sum -c` 只核对哈希清单里有的条目 | `recv_check.sh` 转正前比对清单 ↔ 哈希清单 ↔ 解包产物，每个应收文件有且只有一条校验记录 | v0.9.27 复核（用户合成归档；本地复现） | |
| 收包端 SHA-256 失败，源头在源端 | 清单里的 CIF 是软链、目标没随包（`tar -T` 只收软链本身） | 打包端发现软链一律 `tar -h` 按实体入包；悬空软链退出码 6；收包产物里出现软链拒收 | v0.9.27 复核（用户复测；本地复现） | |
| 验收 0/0 通过，但结果明明在 | 评估清单是空文件——期望集合为空，任何包都「通过」 | 空清单 = 输入错误（退出码 2）；确认传的是 schedule 产出的 `evaluation.jsonl` | v0.9.29 复核 §4（用户复测；本地复现） | |
| 验收通过，下游却用了别的作业的 CIF | 同目录混入别作业的同编号 CIF，`sorted` 首个被认领 | 只认文件名前缀 = 本作业名的 CIF；对不出唯一一份留空 → 按缺结构报 | v0.9.29 复核 §4（用户复测；本地复现） | |
| 验收通过，ipSAE 报「链对不在主表」或原子数组错 | CIF 链 id 错位 / 缺链；`atom_plddt` 截短 | 验收核对体系声明的链全部在、`atom_plddt` 长度 = 结构原子数 | v0.9.29 复核 §4（用户复测；本地复现） | |
| 验收通过，维度却不对 | 清单 / 场景没要求 PAE → 维度核对被跳过 | `--need` 透传打包档位；带了 full_data 就查维度；`checks` 看实际查了什么 | v0.9.29 复核 §4（用户复测；本地复现） | |
| 少拉了 76 / 2400 个 summary | `tar --exclude` 通配符跨 `/` 误杀 seed 级文件 | `find` 精确清单 + `tar -T filelist`（清单在输出根内用相对路径生成），再补拉 | TNFR1:58,173；hy3:66-67；v0.9.26 复核 | 2 次 |
| 回传反复打转（141 MB → 58 MB）；57.6 MB 半截残留被当已拉回 | 中转打转且无断点续传 | 内网推中转 + 手动拉；收包 `stat` 字节数 + `gzip -t` | TNFR1:415,463 | |
| 首次回传方向反了 | tar 流式方向 | 远端打包 → 本地解压；清单先 scp 上去再 `ssh tar -T` | gpcr:1453 | |
| 250 个结构断链 | 软链指向远端 | tar 流式拉回实体，交付前 `ls -L` | gpcr:1450-1455 | 成功经验 |
| 改过的脚本被传坏 | `rsync --append` 用于已改动文件 | 全新上传 | gpcr:607 | |
| map.json 被扫成任务报错；cp 全部失败 | 输入目录混非 job 文件；软链不算文件 | 移出 / 改 cp / 重写路径 | RFD4:113,605；GLP1R:701；Mol-1:350-352 | |
| 首跑 `[unpack] 16=` 残留假象 | 输入 tar 内路径与 runner 约定不一致 | arcname 改对 + 幂等 rm | GLP1R:597 | |
| GB 级传不动 | 网络瓶颈，SFTP 分块不可行 | 先解决网络（中转 / 自建中继 / 物理拷贝） | GLP1R:564 | |
| 解包后还是 tar | 双层嵌套打包 | 二次解压 | GLP1R:383 | |

## C. 启动与进程存活

| 症状 | 根因 | 处置 | 出处 | 复现 |
|---|---|---|---|---|
| 启动命令退出后几分钟进程消失（90 s 还活着，~5 min 死） | 裸 `nohup &` 被会话作用域 / 沙箱延迟收割 | `setsid nohup`（独立语句 + `< /dev/null` + 三重重定向）或 `systemd-run --user --unit --collect` | TNFR1:285,401,516；RFD4:157,1380；ignar:862；collagen:37 | 4 次以上 |
| 三个后台进程同时消失（会话重建） | 命令退出杀整个进程组；tmux / screen 仍在会话 cgroup 内 | `systemd-run --user` | RFD4:1379-1381 | |
| 超时重试后出现 3 个并行 driver | `a && b && setsid … & echo X` 把整条链后台化 | setsid 用独立语句 | ignar:862；HER3:85；Mol-1:456 | |
| 文件没建、进程没起、无报错 | "生成脚本 + nohup 启动"合成一条命令 | 拆两条分步执行 + 单例冒烟 | RFD4:130,156 | 2 次 |
| 348 个 job 全灭（每 job ~36 s） | 单任务输入顶层是 dict；本机 shard 天然合规掩盖了边界 | 顶层包 `[j]` + 1 job 冒烟 | GLP1R:610-612,662 | 348 job |
| 目录未建、runner 写失败、nohup 静默退出 | `cp` 失败短路跳过了启动 | mkdir → cp → 启动分三条 + 启动后核实 | gpcr:989；Mol-1:290 | 2 次 |
| 输出混杂 | 多项目共用输出目录 / 容器名 | 独占目录 + 容器名前缀 + 文件名避开他人前缀 + watchdog 只杀自家 | TNFR1:419,431；Mol-1:305 | |
| 跨机 `ln` 静默失败 | 跨机不能 ln | rsync 分发，每卡单进程 round-robin | Mol-1:300；GLP1R:622 | |
| 满载无空卡；写死 GPU 编号撞车 | 派单前没 survey | survey 空闲卡（<100 MiB）+ 自适应选卡 + 守候脚本 | Mol-1:284,289 | |
| 两批任务共卡 OOM | 两次 launch 间隔太短，后一批被判"空闲卡"；两批同时 survey 会看到同一张卡 | 等前一批占上显存（≥3 min）或合并一次 launch；裸机派单前把本批锁定的 GPU UUID 写进 dispatch.log；有调度器时由调度器按 GRES 分配 ⚠️（未实证） | HER3:44；gpcr:5；v0.9.26 复核 | |
| 三台机器卡在在线检索 PENDING | 输入里的 MSA 路径在容器 / 远端不存在 | `/msa/` 改写或同路径挂载 + 空 MSA 链给 query-only a3m | GLP1R:518,701；TNFR1:421；RFD4:603 | 2 次 |
| 478 × 4 min ≈ 32 h 无效开销 | 每次启动 3–4 min 固定加载 | 给目录一次加载循环处理 | RFD4:604,623；Mol-1:455 | 成功经验 |
| torch 静默回退 CPU（进程 3700% CPU、GPU 0%） | 沙箱后台丢 GPU；容器没注入 GPU | 前台快返回拉起 + 按 SKILL.md §2.3 巡检（30 s 首查，超冒烟冷启动窗口仍无 PID 才算没启动）；容器 `--gpus device=<UUID>` | gpcr:701；TNFR1:580；vnar-feature:1001 | |
| 启动 30 s 后 `nvidia-smi` 查不到进程，被当成启动失败 | 冷启动固定加载 3–4 min，30 s 时还没进 GPU 阶段 | 30 s 只是首次巡检；按冒烟记录的冷启动窗口判异常 | RFD4:604；v0.9.26 复核 | |
| `systemd-run --user` 的任务随登出消失 ⚠️ | 未开 linger 时用户管理器随最后一次登出停止 | 先 `loginctl show-user <USER> -p Linger` 确认为 yes；不满足改 `setsid` 或开 linger | systemd 语义；本机 `Linger=yes`，未做关闭实验 | 未实证 |
| torch `Error 304` | 沙箱拦 CUDA init（读 /proc 被禁） | `nohup setsid bash -c` 挂后台 | vnar-feature:1083-1084 | |
| runner 父进程被杀 | 终端上限顶掉后台命令 | 阻塞式后台运行 + 重启 + 断点续跑 | TNFR1:285,401 | |
| 远端 nohup 挂起 `TimeoutError` | stdin 未重定向 | `< /dev/null`；以进程 + 日志判真伪 | GLP1R:600 | |
| `Flags parsing error: Unknown flag` | 远端引擎版本不同（3.0.0 无 num_recycles） | 用远端可用参数（引擎细节见 structure-prediction-analysis） | RFD4:1025 | |
| 每 job 只跑 1 个默认 seed / 36 s 快速失败 | 引擎顶层须任务列表 + 默认忽略 `modelSeeds` | `[j]` + `--use_seeds_in_json true` + 原生 schema | GLP1R:524,610；Mol-1:152 | 引擎相关 |
| 超配 +1,785 seeds | 全局 seed 池只取首 job 的 modelSeeds | 按 shard 分池 / 单任务拆分 | GLP1R:639-640 | 引擎相关 |

## D. 判活与判完成

| 症状 | 根因 | 处置 | 出处 | 复现 |
|---|---|---|---|---|
| "2380 done" 实为 608 | docker 对不存在的 host 路径自动建空目录 | `find` 计数 cif + summary 两件套 | TNFR1:397,406；GLP1R:714 | 多次 |
| 误报"缺 1,633" | 邻项目 3,575 个 cif 被算进来 | E2 身份核验：文件名 / 任务名前缀属于本批清单 | GLP1R:716-720 | 三犯 |
| 对账本地 cif 为 0（文件其实完好） | glob 层级笔误（3 层 / 4 层） | 一律 `find` | GLP1R:745 | 三犯 |
| 边写边增长的文件被当完成（`md_seg5.nc`、`.rst`） | 文件存在性 ≠ 完成 | 明确终结标记（`.out` 的 STOP / Final、ALL_DONE、队列退出）+ 安全闸 | MD:396-409,756-775 | 多次 |
| 退出码 0 但崩溃 | 内核扩展失效；`tee` 管道吞退出码 | 查产物 + 日志；`${PIPESTATUS[0]}` 紧跟管道 | GLP1R:904；Mol-1:505-509 | 2 次 |
| "Seed N completed" 照常打印但没结果 | batch 模式失败也打印 | 看 `ERR/` + 产物是否可解析 | TNFR1:59；gpcr:1024 | |
| 守候脚本永不触发 / 误报"占用 1" | `pgrep -f` 自匹配 | `/proc/<pid>/cmdline`、`/proc/*/exe`、`nvidia-smi`、PID 文件 `kill -0` | RFD4:534,712,1085；HER3:46；ignar:861；Mol-1:101 | 4 次以上 |
| 残缺缓存被永久复用 | 幂等跳过只看存在性 | 缓存 mtime ≥ 源终结文件 mtime 才跳过；删残留 | MD:772-781 | |
| 端点 STALE（20 体系）/ RMSD 方波 | 改算法 / 续模拟后缓存未失效 | 失效所有层级缓存 | MD:80-86,164-171 | 2 次 |
| 显示"杀掉"实际还活着 | `pkill` 正则经 paramiko 转义失灵 | 启动 / 清理后 `pgrep` 精确复核 | GLP1R:703；Mol-1:523 | |
| 输出文件在但解析失败 | 崩溃留下空壳 txt | 解析前校验内容，不靠存在性跳过重算 | GLP1R:862,948 | |
| 解包后计数必然超阈 | 用总 cif 数而不是逐 job | 每端逐 job 完成计数 | TNFR1:415 |
| cif 与 summary 各 2 份、总数相等，实际只有 1 对匹配 | 按两类文件总数对账，没有按（作业, seed, sample）逐项配对 | `accept_check.py` 按 `evaluation.jsonl` 逐项匹配，分别列缺失 / 额外 | v0.9.26 复核（用户验证 + 本地复现） | |
| 按"每 job N 个 seed"对账怎么都对不上 | 自适应补种子 / 历史复用让各作业预期 seed 数不同 | 派发按 `requests.jsonl`、整体交付按 `evaluation.jsonl`，不手写 seed 数 | v0.9.26 复核 | |
| CIF 在、哈希对，几何 / 下游解析失败 | 空 CIF / 截断文件：存在性与哈希都不查内容 | `accept_check.py` 实际解析结构（Biopython，与几何 / ipSAE 同一入口），解析失败记「结构不可用」 | v0.9.27 复核（用户复测；本地复现） | |
| ipSAE 计算报维度错，验收却是绿的 | PAE 是合法有限方阵（如 2×2 占位），维度 ≠ 结构 token 数 | `accept_check.py` 把方阵维度与结构 token 数（全链聚合物残基总数）核对，不符记「PAE 维度不符」 | v0.9.27 复核（用户复测；本地复现） | |
| 一个作业报 2/2 通过，包里只有一份结果 | 同名同 seed 被 s05 与 s1 两行各自匹配（布局正则不分协议） | 每份物理结果只认领一次，第二行报「归属冲突」并列出认领方；五元组相同的历史复跑行不受影响 | v0.9.27 复核（用户复测；本地复现） | | |

## E. 运行中异常

| 症状 | 根因 | 处置 | 出处 |
|---|---|---|---|
| MSA server 永远 RUNNING 但无进展 | worker 被外部清理杀掉 | 进程表无 worker + 目录 >5 min 无更新 = 死；抢救已产出的 a3m；改两阶段 MSA | ZNF740:42-43,66；Mol-1:313-316 |
| 进程挂起 / 死锁、0% CPU | range 越界触发 C++ 静默死锁 | `/proc/<pid>/wchan` + 组件二分定位 | TNFR1:211 |
| TCPStore broken pipe 循环 | 内核 OOM（356 GB）+ NCCL 误选 tailscale0 | 拆小 seeds + `NCCL_SOCKET_IFNAME=lo` | RFD4:133-138 |
| CUDA OOM | 显存竞争 / 真实超限 / 碎片 | `expandable_segments` + 独占卡 + 分块；个别体系接受排除 | TNFR1:27；vnar-feature:1651；HER3:122 |
| Fast LayerNorm 扩展失败 | 缺 ninja / 内核升级后失效 | `pip install ninja` 或 `LAYERNORM_TYPE=torch` | Mol-1:361；GLP1R:696 |
| `ptxas Unsupported .version` | PATH 拾取了旧 cuda 的 ptxas | PATH 前置新 cuda 的 bin | GLP1R:88-96；VLPIM:75 |
| `TypeError: string indices` | 输入顶层是 dict | 包 `[j]` | GLP1R:611 |
| 单文件 bind mount 报 "not a directory"；容器写盘失败 | runc 系统性失败 + 自动建空目录；workspace 挂了 `:ro` | 改目录挂载 + 清 root 目录；去掉 `:ro` | TNFR1:397 |
| 多容器互相覆盖 | 共享预处理产物文件 | 每容器独立输出目录 | HER3:87 |
| 多卡没加速 / 单卡分片 OOM | 引擎 batch 无数据并行，多卡只能 CP | 按引擎约束分片（见引擎技能） | RFD4:118-124 |
| 输出目录被转小写，幂等永不命中 | 大小写 | `name.lower()` | RFD4:1026 |
| summary 长名 / 短名不同，分析丢文件 | 单一匹配模式 | 双模式匹配 | RFD4:1086 |
| 日志迟迟不出 | stdout 整块缓冲 | `python3 -u` / `PYTHONUNBUFFERED=1` | pdd:1031 |
| 本地 MSA 冷查询极慢 | IO bound（索引 > 内存） | 属正常，热了接近正常；两阶段 MSA 预计算 | Mol-1:453；Mol-1:316；ZNF740:63 |

## F. 回传、清理与权限

| 症状 | 根因 | 处置 | 出处 | 复现 |
|---|---|---|---|---|
| kill 之后 ssh 会话自己断了 | `pkill -f` 自匹配（方括号只保护模式串本身） | 精确 PID kill；独立调用 | ignar:781,861；GLP1R:904；TNFR1:556；RFD4:121 | 5 次以上 |
| 误杀了外部任务（cryoSPARC 需重启） | 杀 GPU 进程前没查身份 | `ps` 查身份，区分自家 / 外部 / 僵尸泄漏 | TNFR1:401 | |
| 误杀邻项目容器 | `docker ps -q \| xargs docker kill` | 不按名字反查要杀谁：只按派单登记的容器 ID 逐个 `docker stop` | TNFR1:431；v0.9.26 复核 | |
| 清理时同项目还在跑的另一批也没了 | 按名字前缀 `grep \| xargs docker kill`——同项目多批次共用前缀；`docker kill` 默认 SIGKILL，跳过收尾 | 派单记录容器 ID；清理前 `docker inspect` 核对归属；`docker stop -t` 优先，kill 仅用于挂死 | v0.9.26 复核 | |
| `docker stop` 等满宽限期才停，收尾没执行 | SIGTERM 只送到容器 PID 1：入口隔着 shell 包装层，或 PID 1 不处理信号 | 入口 `--init` 或 `exec <engine>` | 本机 Docker 29.1.3 实测（七种入口对照） | |
| 产物 mv 失败滞留；"全 FAIL 假象" | 容器产物是 root 属主；`2>/dev/null` 吞了权限错误 | `sudo chown` / `sudo mv` + 显式报错 | HER3:90；GLP1R:703；Mol-1:521 | 多次 |
| 统计里混入残留 | 半截输出 / 空壳目录 | 清单化清理；重跑用 `_retry_` 目录不覆盖 | RFD4:684,1093,704 | |
| 远端残留约 147 MB | 传输 / 部署中间产物 | 及时删并留清单 | GLP1R:565 | |

## G. 通道与工具行为（rssh / paramiko / 沙箱 / 网络）

| 症状 | 根因 | 处置 | 出处 |
|---|---|---|---|
| "ALL RETRIES FAILED" | 断网期把通道失败当脚本 bug；远端脚本根本没部署上 | 先查远端文件 / 日志 | ignar:481 |
| banner error / No existing session | 6 连发打满远端 sshd | 重试风暴后静置 ≥60 s 再单发 | ignar:760 |
| 首 launch 回显被吞 | 守护模板不健全 | 真 SSH 探活（echo 验证）+ 幂等检查 + `pgrep` 防双跑 + 自动拉回 | ignar:836 |
| 中继断流 110 min | 网络 | 远端 nohup 自治（本地断连不影响）；幂等重试器抓窗口 | Mol-1:249；TNFR1:399 |
| watchdog 死循环错杀 | 停滞阈值没按冷启动校准（3090 + 25 seeds 首 cif >10 min） | 阈值 2 → 5 周期 | TNFR1:403-405,419；Mol-1:104 |
| 让路后任务滞留两天 | 让路无回执 | 要回执；快照保鲜 ≤1 巡检周期 | GLP1R:614-616；pdd:232-236 |
| 另一会话已装好，本会话重传 2.39 GB | 跨会话事实丢失 | 部署状态以远端实测为准 | GLP1R:593,661 |

## H. Agent 行为类（元教训）

| 行为 | 后果 | 规则 | 出处 |
|---|---|---|---|
| 跨项目先例不检索 | 断言"引擎无 PAE"，实为命令漏开关 | "引擎限制"类论断落笔前 grep 同工作区 + 官方源码 | GLP1R:658 |
| 观察 → 定论过快（2 例） | "仅 1 seed"实为轮转；"主机重置"实为密钥错 | 观察性结论标"未验证" | GLP1R:659 |
| 宣布未验证 | 报"已安排部署"实为零进度 | 进程 / 产物 / 日志三验 | GLP1R:560-564,660 |
| 跨会话事实丢失 | 重复部署、重复传输 | 以远端实测为准，不信本地记忆 | GLP1R:661 |
| 放量前不冒烟 | 348 job 全灭 | 远端 / 新 schema 强制 1 job 冒烟 | GLP1R:662 |
| 总量验收不做身份核验 | 误报缺 1,633（三犯） | E1 + E2 | GLP1R:720；pdd:248 |
| 让路无回执（E3）；快照过期（E4） | 348 job 滞留两天 | 回执 + ≤1 巡检周期 | GLP1R:614-616；pdd:247-248 |
| 教训只在单一场景生效 | 换语境就失效 | 写"原理 + 场景"双条 | pdd:249 |
| 手写 ad-hoc 部署链 | 多处翻车 | 走成熟模式（两阶段 MSA + 每卡单进程 + `setsid nohup` + 终结标记） | GLP1R:618-625 |
| 同一文件多个编辑并行 / 编辑运行中的脚本 | 后写覆盖先写；跑到一半的脚本被改 | 串行编辑；运行中不改 | vsig4:51；yfnb:157 |
| 凭记忆写数字 / 标识 | 引用错误 | 检索后引用 | collagen:258 |

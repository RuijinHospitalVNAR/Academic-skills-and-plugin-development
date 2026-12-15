# 蛋白质药物设计与科研全链路技能插件 (protein-drug-design)

[English](README_EN.md) | 简体中文

蛋白质药物设计**全链路**技能插件（v0.9.36，**49 项技能**）：

- **计算主线**（6 项自研技能，实证固化）：**序列/结构鉴定 → AI 结构预测与批量分析 → 分子动力学验证 → 结合能与机制深化 → 亲和力成熟**；外加跨引擎的**远端 / 后台长任务执行层**（remote-compute）
- **管理与元技能**（5 项）：skill-manager、periodic-review、project-viz、cognitive-profile、research-dream
- **全链路扩展**（38 项收编技能）：文献调研 → 研究构思 → 采集前实验设计与预注册 → 采集后统计分析 → 学术写作 → 论文审查 → 成果展示（PPT/视频/科研配图/专利草稿/实验日志）

## 目录结构

```text
protein-drug-design-plugin/
├── .trae-plugin/plugin.json          # 插件清单（入口声明）
├── workflow.yaml                     # 工作流编排配置（11 阶段/数据契约/扩展点）
├── install.sh                        # 多 IDE / 桌面 agent 安装适配器
├── data/                             # 技能台账 + 只追加审计日志（skill-manager 产物）
├── templates/skill-template/         # 新技能骨架模板（扩展入口）
└── skills/                           # 49 项技能（含 skill-manager 自管理）
    ├── (计算主线 6 项)               # seq-struct-analysis / structure-prediction-analysis /
    │                                 # md-simulation-workflow / protein-design-workflow / affinity-maturation /
    │                                 # remote-compute（远端 / 后台长任务执行层）
    ├── (管理与元技能 5 项)           # skill-manager（添加/合并/下架+台账审计）/
    │                                 # periodic-review（周期回顾+daily_audit）/ project-viz /
    │                                 # cognitive-profile / research-dream
    ├── (科研全链路 18 项)            # academic-writing / bizard / scispark / experiment-design /
    │                                 # statistical-analysis / papercheck / visual-deck-builder / ...
    └── (nature-skills 20 项)         # nature-writing / nature-reviewer / nature-paper-card /
                                      # nature-figure / nature-paper-to-patent / ...
```

## 技能清单

### 计算主线（自研 6 项）

| 技能 | 内容 | 实证来源 |
|---|---|---|
| **seq-struct-analysis** | 家族鉴定三步定案法（BLAST/Jackhmmer/MMseqs2 + Foldseek/TM-align）；数据采集（NCBI/UniProt/RCSB/AFDB + **SAbDab2 本地缓存**/CoVAbDab/OAS/IMGT/IEDB）；抗体编号（**ANARCII transformer 优先，VNAR 必用 `-t vnar`**）；MEME motif 发现 | 290aa 未知蛋白→α/β水解酶定案全流程 |
| **structure-prediction-analysis** | AF3/Protenix/OpenDDE 批量推理（MSA 先行+多卡 round-robin+传输瘦身）；双轴四象限结果分析（含 targeted epitope 与膜侧判定） | MC2R/MC4R VNAR 项目（151 候选×100 seeds） |
| **md-simulation-workflow** | AMBER 全流程（BCC/RESP 参数化→tleap 三道守卫→平衡生产→cpptraj）；收敛双判据（核心区 RMSD+块平均 SEM）；五引擎对比；CpHMD/QM/MM/MM-GBSA 口径 | A9 尿酸酶 + 48 体系 500-769ns |
| **protein-design-workflow** | 任务路由、11 阶段数据契约、算力排期基线、场景配置层与扩展接入 | 编排层设计 + MC4R/GLP1R/TNFR1 场景化 |
| **affinity-maturation** | 抗体/纳米抗体多位点亲和力成熟、跨引擎突变文库、级联漏斗与融合排名 | TNFR1 战役固化 |
| **remote-compute** | 远端 GPU 服务器与本机后台长任务的**执行层**规范：连接档案 → 传输 → 冒烟放量 → 派单（`setsid` / `systemd-run` / 前台快返回）→ 判活判完成（三验、产物实数、按清单逐项核对）→ 回传验收（必需产物清单 + 逐项 SHA-256 + 三方核对 + **结构实际解析、PAE 维度、结果唯一认领**）→ 清理让路（**验收全绿才清原件**）；八条铁律 + 按症状检索的排错索引 + 经验回流机制；配套 `scripts/`：`pack_results.sh` / `recv_check.sh` / `accept_check.py` / `selftest_rc.py` | 约 20 份项目 handoff 的实踩记录（2026-09 → 2026-12），逐条标注出处与复现次数；v0.9.26 / v0.9.27 复核的复测与实测并入 |

### 管理与元技能

**skill-manager** —— 技能生命周期管理：添加/合并/下架的半自动流程（对比分析后三选一决策）、台账与只追加审计日志、单个+批量双模式（详见下文专节）。

**periodic-review** —— 跨项目周期性回顾（日/周/月/季/年五层，元工作流技能，不注册 workflow stages）：聚合各项目 `handoff-*.md` 生成周报状态矩阵（机器聚合区/用户决策区分离，最新周报「本周优先级」= 后续对话默认行动序）；月度优先级兑现率与教训升格审查；季度发表/交付锚点评估（前瞻层）；新会话冷启动协议。自带 `scripts/` 可移植 **daily_audit 三件套**（只读静态审计器 v1.1：cron 03:00 巡检产出物异常，`--since-days` 时间窗、BLAST 无表头 TSV 假阳治理、同文件去重；部署五步指引见 SKILL.md）。

**project-viz** —— Mermaid 项目进程可视化：进度 gantt/timeline、pipeline/工作流示意图、handoff 文字→时间线复盘；pre-commit 钩子在 handoff 变更时自动刷新进度图。

**cognitive-profile / research-dream** —— （收编）用户偏好画像渐进构建 / 科研记忆巩固（USER·SOUL·MEMORY + 周期"梦整理"）。

### 全链路扩展（收编 38 项）

| 类别 | 技能 |
|---|---|
| 文献与研究构思 | scispark、sci-employee-deep-research、giiisp-paper-search-apis、nature-academic-search、nature-literature-pipeline、nature-citation、nature-paper-card |
| 研究设计与统计 | experiment-design（预注册/DOE/功效）、statistical-analysis、research-baseline-builder、nature-statistics、nature-experiment-log |
| 学术写作与审查 | academic-writing、scientific-humanization、papercheck、thesis-audit-reviewer、nature-writing、nature-polishing、nature-reader、nature-reviewer、nature-response、nature-ref-verifier |
| 成果展示与转化 | visual-deck-builder、bizard（798 例生物医学图表集）、practical-course-producer、manim-agent、giiisp-scientific-image-generation、nature-paper2ppt、nature-image2ppt、nature-figure、nature-paper-to-patent |
| 申报与数据合规 | nature-proposal-writer、nature-data、nature-downloader |
| 工具与元技能 | find-science-skills、skill-criticagent、mcp-criticagent、nature-shared |

> 触发面治理：与计算主线重叠的 4 项（experiment-design / statistical-analysis / scispark / research-baseline-builder）已在 description 加注**边界声明**（如"MD 收敛判据走 md-simulation-workflow"），防止双重触发。

## 工作流总览

```text
[0a]scispark 文献构思 ─[0b]experiment-design 预注册
  v
FASTA ──[seq-struct-analysis]──> 家族归属+结构锚点
   └──[structure-prediction-analysis]──> model.cif+置信度 ──> 四象限/口袋分析
          └──[md-simulation-workflow]──> prmtop(守卫) ──> 轨迹+收敛 ──> ΔG±SEM/机制
                └─[statistical-validation]─[writing]─[review]─[presentation]
```

11 个阶段的完整契约见 [workflow.yaml](workflow.yaml)。

**管线图**：由 workflow.yaml 自动生成的端到端管线图见 [docs/pipeline-viz.md](docs/pipeline-viz.md)。

## 安装使用（多 IDE / 桌面 agent 适配）

**零命令安装**：把 [agent-install.md](agent-install.md) 里的提示词整段复制给你的 AI 助手，它会自动完成克隆、检测、安装与验证（中英文提示词均备）。

仓库自带 `install.sh`，按目标工具把 `skills/` 复制到其技能目录：

| 目标 | 命令 | 技能目录 |
|---|---|---|
| Trae / Trae CN | `bash install.sh trae` | `~/.trae-cn/skills`（或 `~/.trae/skills`） |
| Claude Code | `bash install.sh claude` | `~/.claude/skills` |
| OpenAI Codex CLI | `bash install.sh codex` | `~/.codex/skills`（`$CODEX_HOME`） |
| Cursor | `bash install.sh cursor` | `~/.agents/skills` + rules 指向行 |
| Windsurf | `bash install.sh windsurf` | `~/.agents/skills` + rules 指向行 |
| OpenCode | `bash install.sh opencode` | `~/.config/opencode/skills` |
| OpenClaw / 桌面 agent | `bash install.sh openclaw` | `~/.agents/skills`（agents-skills 规范） |
| 帮助 | `bash install.sh list` | — |

适配原理：Agent Skills 规范（agentskills.io）已是跨工具通用标准，各工具差异只在技能目录位置。Cursor/Windsurf 无原生加载器，脚本会打印需加入项目 rules 的指向提示。社区 CLI 替代：`npx skills add RuijinHospitalVNAR/Academic-skills-and-plugin-development --skill '*' --yes --copy`。

### 技能可见性与英文化策略

技能分两层：**description**（常驻系统提示、决定触发，受众最先看到）——已全部双语化（中文技能补 `EN:` 摘要行，英文技能补中文触发词行）；**正文与 references**（触发后才加载）——保持中文为主：实证记录为中文原文，机械翻译易失真，重参考资料按需逐步英文化。

### 运行依赖、自检入口与外部资产（protein-design-workflow 核心）

- **Python 依赖**：Python ≥3.10 + `pyyaml`（场景配置）+ `numpy`（分位数）+ `biopython`（几何门，按需导入）。
  schema 校验器零依赖；`pip install pyyaml numpy biopython` 即可。
- **自检入口**：`python3 skills/protein-design-workflow/core/pdd.py selftest`——8 组回归用例只用合成场景，
  **不需要任何外部资产**（只用合成场景与仓库自带的 `scenario.yaml`，不读序列/MSA/结构）；GitHub Actions（`.github/workflows/core-selftest.yml`）在 push/PR 时跑同一入口
  （Python 3.10/3.12 矩阵），并检查公开仓库不含案例 `sequences/`、干净克隆对真实场景报缺资产、模板按设计在 id 处失败。
- **真实场景的外部资产**：三个案例（`mc4r-vnar` / `glp1r-vhh` / `tnfr1-vhh`）的靶点/对照 `sequences/`、
  MSA、参照结构与引擎输出**不在公开仓库**（`.gitignore` 排除）。干净克隆 `validate` 会明确报缺哪些资产，
  按各案例 README 放置后即可通过；本地「完整案例验证通过」与「公开仓库内容」是两件事。
  结构预测引擎（Mol-1 / OpenDDE / AlphaFold3）由部署端提供，核心只生成输入与解析结果，不调度 GPU。

## 技能生命周期管理（skill-manager）

内置 `skill-manager` 技能管理本插件全部技能的**添加/合并/下架**：

- **ADD 半自动流程**：信号采集（踩坑≥2次/排错>1h/用户点名）→ 草案生成（关键点询问用户）→ `compare.py` 与现有技能算相似度（description Jaccard + 正文 bigram + 触发词冲突）→ 按阈值三选一（**吸收/合并/拒绝**）→ `ledger.py` 登记
- **REMOVE 流程**：识别信号（平台下线/长期零触发/职责被覆盖）→ 用户确认 → 自动 tar 备份 + 三处删除（插件/用户级目录）+ workflow.yaml 引用清理
- **可追溯可审计**：`data/skills-ledger.json` 台账（每技能全决策历史）+ `data/audit-log.jsonl`（**只追加永不改写**，含 user_confirmed 位）
- **单个 + 批量双模式**：单命令或 `ledger.py batch <file>`；批量前支持 `--dry-run`

## 数据来源与致谢

| 资源 | 用途 | 出处 |
|---|---|---|
| NCBI E-utilities / BLAST / IgBLAST | 序列检索与采集 | ncbi.nlm.nih.gov |
| UniProt REST | 蛋白注释 | uniprot.org |
| RCSB PDB / AlphaFold DB | 结构获取 | rcsb.org / alphafold.ebi.ac.uk |
| SAbDab2 及其 AI/ML 训练集 | 抗体-抗原结构与 split | Capel et al. 2026, bioRxiv doi:10.64898/2026.06.16.732554；数据 Zenodo 20083995 (CC-BY 4.0) |
| CoVAbDab / OAS | 抗体序列库 | OPIG (opig.stats.ox.ac.uk) |
| Bizard 图谱 | [openbiox/Bizard](https://github.com/openbiox/Bizard) | 798 例 R/Python/Julia 可复现图教程与图型索引（CC-BY-NC） |
| ANARCII | 抗体编号（transformer，原生 VNAR 模型） | github.com/oxpig/ANARCII (BSD-3) |
| MMseqs2 / HMMER / Foldseek / MEME Suite | 序列/结构检索与 motif | 各官方发行渠道 |
| nature-skills | 收编 20 项 | github.com/Yuan1z0825/nature-skills (Apache-2.0) |
| ipSAE（Dunbrack Lab `ipsae.py`） | 接口置信度：S0.5 可选第二轴 + 几何判据；`core/vendor/ipsae.py` 为官方脚本**原样副本**（文件头许可声明保留） | github.com/DunbrackLab/ipSAE (MIT) |

## 扩展指南

- **新增执行技能**：走 skill-manager 流程，或手动复制 `templates/skill-template/` → frontmatter 写触发条件 → workflow.yaml `stages` 注册 → plugin.json keywords 补触发词 → `ledger.py add` 登记。
- **接入新 MD 引擎**：在 md-simulation-workflow/references/md-engine-comparison.md 注册档位即可，编排层零改动。
- **共享约定**：官方工具优先（手写脚本先与官方输出比对）；完成判定认终结标记不信文件存在性；所有参数标实证来源；每项目独立 handoff。

## 版本

- **v0.9.36**（2026-12-15）：**二十四次复查修复（v0.9.35 复查清单：同一输入改用不同候选 ID 时合并顺序改变筛选结论 + 配套文件冲突掩盖 summary 哈希冲突 + 验收端与评估端预期数不一致 + 损坏缓存专项）**——① **同一键不得对应多个候选 ID（P1）**：同一条输入换用两个候选 ID 复用同一历史作业时，合并清单让同一候选从 PASS 变成 DROP（预期 seed 数也从 5 缩为 2，仅看完整性标志发现不了）。`load_request_map` 对同一 `(引擎, 协议, 作业名, seed)` 出现不同候选 ID 即拒绝并列出冲突 ID、文件名与行号（不再「保留首行 ID」）；验收与核心共用同一套清单校验，三个入口一致；如需合并别名须显式记录代表 ID 与别名（[6f]、selftest_rc A23）。② **summary 哈希核对优先于配套文件冲突（P1）**：拆出 `_summary_problem`，同路径所有有效登记的 summary 哈希**先**核对、配套文件问题**后**处理，按最高严重程度决定是否中止——summary + full_data / summary + CIF / 三者同时改写在两种缓存顺序下都 `fatal` 并能追溯到缓存文件与行号；仅配套文件变化仍局部恢复（[6f]）。③ **验收端共用替代关系（P2）**：`accept_check` 改用核心 `load_request_map`（同键冲突核对 + `superseded` 移除）：被替代的旧作业不再计入预期——补跑返回前 0/1、返回后 1/1，验收与评估对同一组结果给出一致结论；旧文件若随包出现按额外结果处理（selftest_rc A23）。④ **损坏缓存专项（P2）**：声明了配套文件路径就必须带有效哈希（空串 / null / 缺键 → 隔离，打标侧 `reused_assets` 同样不认，异常文件不得参与评估；完全没登记配套文件的历史结果保留兼容）；布局解析后核对登记的作业名与 seed，不一致按归属不明隔离并标 `untrusted_identity`（调度不得用不可信的 seed 分配补跑身份）；可选字段类型在归组与路径处理**之前**统一校验，`engine_key=[]` / `pae_path=5` / `pae_sha256=[]` / `seed='oops'` 等一律转成带文件名与行号的诊断，调度不再对已判坏的值调用 `int()`（[6f]）。**本轮未改任何门值与三场景配置**；remote-compute selftest 127 项（验收 82 / 打包收包 34 / 端到端 11）。
- **v0.9.35**（2026-12-14）：**二十三次复查修复（v0.9.34 复查清单：合并缓存时文件顺序改变哪些记录被复用甚至是否中止 + 合并首轮与复用轮清单时清单顺序改变读数和标签 + 旧任务被替代后几何仍算缺失 + 异常登记漏检）**——① **缓存先按规范化路径收集全部来源、再逐条校验、最后才决定是否复用（P1）**：修复前首条记录通过文件核对之前就记下路径归属、同路径同指纹的后续行直接跳过，于是「哪个缓存在前」决定了哪些记录被复用、是否中止（旧无原料的登记在前 → 5 个 seed 提示补原料 / INCOMPLETE；完整登记在前 → OK/PASS；同一路径改写后重新登记时 summary 变化旧在前 fatal、新在前无告警复用 5）。现在：同路径多指纹或任一有效登记的 summary 哈希与现文件矛盾 → 两种顺序都中止并报来源文件与行号；登记信息相容时优先采用已通过核验且配套文件齐全的一条、只计一次（选择与传入顺序、行顺序无关）；同一 summary 的配套文件登记冲突 → 保守隔离该路径并保留审计记录；不同路径的独立重复测量保留。回归断言四种顺序（两个 `--cache` 互换、单 JSONL 内行序互换）下体检结论 / 复用数 / 补跑数 / `ipsae_rerun_seeds` / 打标结果一致（[6e]）。② **同一键不得混用「本轮新提交」与「历史复用」两种身份（P1）**：归属有歧义（新结果与登记路径无法区分）→ 验收退出 2、打标 / 几何拒绝并列出冲突行，提示改用覆盖本轮新提交与历史复用项的最新完整 `evaluation.jsonl`（修复前合并首轮与复用轮清单时标签随 `--requests` 顺序翻转：10 条读数 / 0.50 / REVIEW ↔ 5 条 / 0.90 / PASS）；指纹一条有一条无同样拒绝；不同协议、不同 seed 与多条合法复用登记（指纹一致）照常合并（[6e]、selftest_rc A22）。③ **被替代的旧作业整体从清单移除（P2）**：补跑行 `superseded` 点名的 `(引擎, 协议, 作业名, seed)` 不再计入预期集合、不再合成缺失记录、不再按登记路径读取（修复前合并首轮与补跑轮清单时几何多报一条 seed 缺失、0.833、PENDING）；作业名精确匹配，同 seed 的合法独立复跑不受影响。④ **异常登记不再漏检（P2）**：登记哈希必须非空且为 64 位十六进制（空哈希不得跳过核验，无法核验即隔离）；缓存 `iptm` 必须与已核验的 summary 实际读数一致；必需字段与类型异常（`seed=null`、缺 `job_name`、`format_version=null`、`result_path=null`、`fingerprint=[]`）一律转成带文件名与行号的诊断、坏行进入隔离逻辑，不再抛 TypeError / KeyError。**本轮未改任何门值与三场景配置**；remote-compute selftest 120 项（验收 75 / 打包收包 34 / 端到端 11）。
- **v0.9.34**（2026-12-14）：**二十二次复查修复（v0.9.33 复查清单：补跑前已隔离的旧文件仍能产生预筛信号 + 同一作业的体系声明冲突使验收与打标受输入顺序影响 + 旧缓存隔离覆盖升级与异常文件 + 回执计数与 CSV 说明）**——① **补跑与被替代的旧文件可区分（P1）**：补跑沿用旧作业名与 seed，扫描范围覆盖新旧目录时，被体检隔离的旧文件被新提交行按作业名 + seed 认领——补跑前 5/5 PASS、S1 两列 True/True，补跑后新旧两条按同 seed 取中位 0.525 → REVIEW。现在补跑作业名追加**运行标识** `--r<6 位>`（由缓存文件 + 行号 + 结果路径 + 登记哈希决定，缓存状态不变时重跑 `plan` 不改名；输入指纹不含作业名，补跑仍是同一输入），清单行带 `superseded`（被隔离记录的作业名 / 结果路径 / 登记哈希 / 缓存文件与行号 / 原因）与 `resubmit_tag`；打标与几何共用 `claim_scan_record`，被隔离路径**先于一切认领**被排除，归属不到 `(base, seed)` 的隔离记录（行损坏 / 缺字段）让本轮全部新提交保守带标识。回归：补跑前两种扫描范围都 PENDING、补跑后都只纳入 5 条有效读数，标签 / 两项预筛判断 / 缺失计数一致，合法的多次独立复跑照常保留（[6d] ⑬）。② **清单体系必须与协议声明一致（P1）**：协议**声明了固定体系**时清单只能省略（继承协议）或填同一个，显式填另一个已声明体系即拒绝并带 `<清单>:<行号>`；同一 `(引擎, 协议, 作业, seed)` 的多行体系或输入指纹不同同样拒绝并列出冲突行。修复前同一键取**最后一行的体系**（先三元后二元 5/5 通过、对调 0/5），打标又取第一行——同一份清单在两个环节采用不同体系。现在结论与行顺序、多份清单的传入顺序无关，体系与指纹都一致的多份历史测量全部保留（核心 `load_request_map(paths, scn=…)` 与 `accept_check` 同一口径；selftest_rc A20、[6d] ⑭）。③ **旧缓存隔离覆盖升级与异常文件（P2）**：加载与体检合并为**一趟扫描**，问题分 `recoverable`（结果文件缺失 / 行格式损坏 / 作业名错配 / 登记的 full_data 与结构缺失 · **哈希变化** · 无效 · **不是当前引擎布局会认领的那一份** → 只隔离这一条、产生部分计划）与 `fatal`（来源冲突 / summary 内容变化 / 缓存文件读不到 → 整批中止）；已登记哈希变化**尽早报告、不自动接受变化后的内容**；`plan.json` 的 `cache_audit` 保留缓存文件名 / 行号 / 结果路径 / kind（[6d] ⑪⑮）。④ **回执计数口径统一（P3）**：每一项满足 `applicable = executed + not_executed`，`skipped` 单列政策上不适用范围的行，计数取实际执行处，各项 JSON 字段一致（修复前缺整份结果时结构解析项显示「适用 1 / 执行 0 / 未执行 0」，坏 CIF 时 PAE 维度项显示「适用 0 / 未执行 1」；selftest_rc A21）。⑤ **CSV 说明（P3）**：`n_unconfirmed` 进导出表（此前只在 `reason` 文本里）。**本轮未改任何门值与三场景配置**；remote-compute selftest 116 项（验收 71 / 打包收包 34 / 端到端 11）。
- **v0.9.33**（2026-12-14）：**二十一次复查修复（v0.9.32 复查清单：归档档位冲突仍可跳过结构检查 + 标准布局缺带编号 CIF 时认领别家结构 + 升级前异常缓存占满本轮计划 + 四项可复现问题）**——① **归档档位与旧开关冲突（P1）**：`accept_check.py` 原来先查命令行冲突、后读 `.ship/need.txt`，归档带来的新约束没有重新参与冲突检查——归档 `ipsae` + `--summary-only` 退出 0 且 5/5 通过，归档 `struct` + `--need struct --summary-only` 同样放行。现在解析顺序固定为「先读归档 → 核对显式 `--need`（与归档不一致退出 2）→ 定最终档位 → 再统一处理旧参数与冲突」：最终档位是 `struct` / `ipsae` 却叠加 `--summary-only`、最终档位是 `summary` 却叠加 `--require-pae`，一律退出 2；档位文件内容非法退出 2；没有 `.ship/need.txt` 的历史包保留原合法用法（selftest_rc A17 六组合）。② **标准布局缺带编号 CIF 时认领别家结构（P1）**：目录里只放一份无编号的 `other.cif` 时，打包端正确退出 4，但本地直读走「单样本目录」回退取排序首个——直接验收 5/5、登记 5 条且结构指向 `other.cif`、再次调度复用 5、打标 PASS。现在标准布局（mol1 / opendde 且无 `path_regex`）下唯一合法的 CIF 是 `<job>_sample_<n>.cif`，目录里没有带编号结构即 `structure = None`（缺结构）；AF3 单样本目录与显式自定义布局保持各自规则（核心 selftest [6d] ⑥–⑨）。③ **升级前的异常缓存仍占满本轮计划（P2）**：用旧版缓存 + 新版调度 / 打标时，作业名错配与字符串 `atom_plddt` 两类坏记录被判为「已完成」——复用 5、新提交 0、打标 INCOMPLETE（新版打标已阻止错误结论，但调度仍不补跑）。新增只读体检 `identity.audit_cache(paths)`（逐条报 `{cache, line, job_name, seed, result_path, reason}`：结果文件缺失 / 哈希不符 / summary 文件名作业名与目录作业名错配 / 登记的 `pae_path` 无效 / 登记的 `structure_path` 不在），`scheduling.plan` 在 `load_cache` 之后调用并**只隔离坏记录**（其余照常复用，不整份作废），`info["cache_audit"]` 列出受影响的 seed，CLI schedule 打印 ⚠️（[6d] ⑪）。④ **`atom_plddt` 漏查 ±inf（P2）**：`1e999` 读进来就是 inf，修复前 5/5 验收、登记复用、打标 PASS；`full_data_problem` 统一有限数值校验（NaN / ±inf 一律无效，[6d] ⑩ / selftest_rc A19）。⑤ **检查计数把上游缺失算成通过（P2）**：缺全部结果的行仍显示「结构存在 / 必需 PAE」各 1/1 通过，维度与原子数组的互斥分支只报其一；计数改取实际执行处（`n_rec_rows` / `n_pae_need_seen` / `n_struct_seen` / `n_dim_seen` / `n_atoms_seen` / `n_fd_seen`），上游缺失记 `not_executed`，两个尺寸检查改为独立判断（selftest_rc A18）。⑥ **清单三元组校验（P2）**：引擎 / 协议 / 体系必须在场景声明，且协议声明的引擎要包含该行 `engine_key`，否则退出 2 并带 `<清单路径>:<行号>`（修复前体系显式合法时不存在的协议照样通过、未知 `engine_key` 抛未捕获异常；selftest_rc A14 三例）。⑦ **`gates` 类型守卫（P3）**：`gates` 或 `gates.s1` 误写成字符串时 validate 抛 AttributeError；现在先确认两级节点都是映射再做 `off` 归一，类型不对按 `ScenarioError` 报清楚（[6d] ⑫）。⑧ **文档字段（P3）**：远端 SKILL.md 与排错表仍引用旧字段 `checks_executed / checks_skipped`，已全部改为 `checks` 并注明迁移方式；remote-compute selftest 分组计数更新为 62 / 34 / 11（共 107 项）；core README 补 `manifest_verified` 语义提醒（`True` 只表示传了清单，待回传 / 未确认的历史登记 / seed 子集同样为 True）。**本轮未改任何门值与三场景配置**；未做：登记前复用结构与数据尺寸校验（当前登记只复用 `full_data_problem`）、用真正由上一版生成的缓存做升级回归（本地用例是当前版本登记后再写坏文件）。
- **v0.9.32**（2026-12-14）：**二十次复查修复（v0.9.31 复查清单：同前缀另一套文件被登记给原作业 + 损坏字段进可复用缓存 + 导出表无法还原决定 + 四项验收边界）**——① **作业名错配（P1）**：目录 `J` 里放一套 `J_rerun_*` 文件（重跑后缀 / 合并目录 / 拷错位置），修复前被当成 J 的结果——验收 5/5、登记 5、复用 5、打标 PASS。现在核心 `scan_records` 交叉核对目录与 summary 文件名的作业名，错配带 `name_mismatch`（两边名字）**不认领**；登记 / 打标 / 几何 / 校准一律跳过并报告；CIF 只认精确 `<job>_sample_<n>.cif`（不再用 `startswith`，`J_rerun` 不算 `J`）、样本编号取文件名**末尾**（候选名可含 `_sample_42`）；`pack_results.sh` 源端就拦（新退出码 7）。历史批次若用过重命名，先只读核对每条缓存的 `job_name` 与各文件名。② **结构置信度字段损坏仍进缓存（P1）**：`atom_plddt` 写成字符串时修复前验收 5/5、登记与复用各 5，到 label 才 INCOMPLETE。新增核心共享校验 `identity.full_data_problem`（JSON / 全有限数值方阵 / `atom_plddt` 若提供须为数值列表；字段缺失仍合法），**只要配对了 full_data 就必须有效**——文件在却损坏一律拒绝登记，验收与登记共用同一函数；无 PAE 要求时随包的非方阵也点名。③ **S1 策略没写进 CSV（P2）**：三次 CLI 汇总正确、三个 CSV 哈希完全相同。CSV 增 `s1_ipsae_veto_policy`、`s1_ipsae_vetoed`（逐行按生效策略算，未评估留空）、`manifest_verified`；读回可复现否决与新增淘汰计数；YAML 裸 `off` 按 off 处理、`true` 明确报错。④ **四项验收边界**：`reused` 非 JSON 布尔 → 退出 2（修复前字符串 `"false"` 被当成全部复用、空目录也通过）；清单引用未声明体系 → 退出 2（修复前链校验被静默跳过）；`--need ipsae --summary-only` 等冲突选项拒绝；回执逐项列「适用 / 执行 / 通过 / 跳过」，零条可验时明确显示（不再把维度 / 原子数组同时列在已执行与已跳过）。⑤ **档位随归档保存**：`pack_results.sh` 写 `.ship/need.txt`，`accept_check.py` 读回自动采用、与显式 `--need` 不一致即报错。阈值数值不动；MC4R 的 `drop` 策略与 `provisional_discard` 标记保持（按建议不因软件复测调整）。验证：核心 selftest 全绿（[6d] +作业名错配 / 末尾编号 / 精确 CIF、[9] f3b CSV 还原与 YAML off、full_data 共享校验）；remote-compute **96/96**（验收 51 / 打包收包 34 / 端到端 11）；三真实场景 validate 全过。
- **v0.9.31**（2026-12-14）：**十九次复查修复（v0.9.29 复查清单：两处 S1 完整性 P1 + 汇总口径 + 简写线归属 + 远端验收四个边界）**——① **子集 / 未确认旧登记被重新写进第三列（P1）**：前两列已清空，终判分支却只看「阈值表有没有 S1 门」又把 `ip_state` 写回 `s1_ipsae`——只筛第三列的下游会把未确认完整的候选当晋级信号。修复：三列同一留空口径（`not (subset_active or n_unconfirmed)`），普通 `ipsae` / `s05` 保留供分诊；selftest 子集 / 旧登记用例同开 ipSAE 与 S1 门断言三列与汇总。② **示例命令没有提供计划清单（P1）**：兼容口径按发现的文件计数——同一份 1/100 的结果，不传清单显示 `LOW_SEEDS + 双轴 True`，传清单才是 `PENDING + 三列留空`。OD 示例加 `--requests <plan>/evaluation.jsonl`；CLI 在未传 `--requests` 时打「完整性未核实」提示（正式晋级须传清单或独立完整性证据，不把协议总 seed 数硬套到按需补跑批次）。③ **汇总口径**：`s1_ipsae_newly_vetoed` 单列「前两列原本都过门、仅因 ipSAE 被否决」的候选（评价增量价值只看这一组）；多版本候选带版本标识；策略字段对全部行一致（含 INCOMPLETE 行）；前两列标明为**候选级预筛**（同一个中位数对两个门值比较，不是 gate v2 的主导簇 + 簇内占比双轴本身），外部双轴须按（候选, base_fingerprint, 引擎, 协议, 体系）关联。④ **简写线归属**：多引擎 / 多体系场景用不分引擎的 `ipsae_discard / ipsae_review` 会被**全部**组合读到同一条线（修复前通过校验）→ validate 拒绝，须写 `gates.s05.ipsae.<engine>.<assembly>`；GLP-1R / TNFR1 注释改指嵌套写法；「无需单独标定」改为「当前复用同引擎、同体系、同口径的既有门线，独立验证待完成」。⑤ **远端验收四个边界**：空评估清单配非空结果曾 0/0 通过 → 空清单 = 输入错误（退出码 2），全部 `reused=True` 才通过并注明「无新结果可验」、夹带照拦；同目录混入别作业同编号 CIF 曾选到别家文件 → 核心 `scan_records` 与 `pack_results.sh` 两头只认 `<job>_sample_<n>.cif`、真重复歧义留空；错链 / `atom_plddt` 截短曾通过验收 → 核对体系声明的链全部在、数组长度 = 结构原子数；打包档位未透传 → `--need <need>`，且**带了 full_data 就查维度**（不受「要不要 PAE」门控），`checks_executed / checks_skipped` 列明实际检查。验证：核心 selftest [2] 21/21 拒绝、[6d] CIF 三例、[9] f2/f4 三列与新增淘汰口径全绿；remote-compute 85 项全过；三真实场景 validate 全过。
- **v0.9.30**（2026-12-14）：**ipSAE 证据边界复核：否决策略可配置 + 暂定线标注 + 循环论证注记（用户复核 v0.9.29）**——用户核查 MC4R 阈值后判断：ipTM 四值（0.501 / 0.682 / 0.441 / 0.725）合理；OD ipSAE 复核线 0.453 相对合理；**弃置线 0.150 偏宽松、稳定性不足**，且整套阈值只经候选库分数分布确定，**尚未通过实验阳性 / 阴性数据验证**——作为 S1 一票否决条件证据不够。采纳并落地：① **否决从硬编码改为场景策略 `gates.s1.ipsae_veto`**（`drop` 默认 = 仅弃置级否决、`review` = 复核级也否决、`off` = 不否决）；**非 PASS 候选无论策略如何都留痕**（`s1_ipsae_veto` / `s1_ipsae_review`），供复核与实验优先排序。MC4R 显式写 `drop`。② **线节点的证据状态**：schema 新增 `status`，MC4R 弃置线标 `provisional_discard`——数值照常生效，但暂定线只配宽档策略。③ **循环论证注记**：S1 池 18 个设计同时参与定线与效果评价，其 15/18 贴零把合并背景的 P50–P60 拉低——这是合并线（0.150）比 RFD4-only 线（0.236）低 36.4% 的主因；复核线 0.453 两种背景池下稳定（−5.8%）。④ **实验回验清单**写进场景 note：区分表达失败 / 结合阴性 / 功能阴性分别评价 ipTM、ipSAE-max、ipSAE-min 与联合判据，按设计家族划分验证集；ipTM / ipSAE 分歧候选优先送实验。⑤ **同型口径纠正**：MC4R 设计骨架是 VNAR、阳性 pN162 是 VHH 且结合模式不同（正构口袋 vs 口沿表位）→ `same_type=False`，轴二门 0.725 为纯背景项；「阳性 −0.10」项只在骨架与结合模式都相同时参与，且是抬高轴二门的下界项。其余阈值**一律不动**；三元 ipSAE 继续只报告；ipSAE-min 继续报告不设门；Mol-1 ipSAE 继续独立标定。validate 新增拒绝「非 off 但没有任何 ipSAE 线」的空转配置。验证：核心 selftest [9] 新增 f3 策略块（三策略的否决 / 留痕、非法策略 schema 拒、空转配置 validate 拒）全绿；三真实场景 validate 全过。
- **v0.9.29**（2026-12-14）：**S1 晋级接入 ipSAE 第三列（形态 A，用户定稿）**——S1 双轴（`s1_in_pool` 聚类池下限 / `s1_axis2_highconf` 轴二高置信，均 ipTM 口径）之外新增 **`s1_ipsae` 三态列**：复用场景 `gates.s05.ipsae` 已标定的「引擎 × 体系」线判 PASS / REVIEW / DROP，**无需单独的 S1 ipSAE 标定**；晋级口径升级为「双轴过门 **且 `s1_ipsae ≠ DROP`**」——ipSAE 弃置级即使 ipTM 双轴过门也否决晋级（解体型 ipTM 可以很高，ipSAE 才看界面特异性）。留空规则与既有口径一致：场景未设线的引擎 × 体系、阈值表无 S1 门（`s1_pool_floor` / `s1_axis2_highconf` 均缺）、PENDING / INCOMPLETE / seed 子集 / 混旧登记行 → `s1_ipsae = None`。配套：CSV 增列；`summarize_labels` 增 `s1_ipsae_veto`（被否决候选清单）；CLI 对 veto 候选打印 ⚠️。落地即用：MC4R 的 OD 批（orthogonal.binary 0.150/0.453）自动生效，Mol-1 批在 `gates.s05.ipsae.primary.binary` 定线（TNFR1 已备锚点 0.9087/0.9096）后生效；GLP1R / TNFR1 场景 note 注明设线即获得 S1 否决列。Rosetta 能量不进 S1 门——维持「S2 flag（+20 REU）/ S4 Germinal relax dG 主读」分工（能量须在弛豫结构上算，pack-only 废弃实证 ρ=0.007）。验证：核心 selftest [9] 新增 f2 用例块（DROP 否决双轴过门、无 S1 门 / 未设线 / INCOMPLETE 留空、CSV 表头、veto 汇总）全绿；三真实场景 validate 全过。
- **v0.9.28**（2026-12-12）：**十八次复查修复（`remote-compute` 验收可用性 + 唯一认领 + 收包三方核对 + 源端软链，2 个 P1 + 2 个 P2）**——v0.9.27 复核：正常批次端到端已通，**「验收通过」要能作为远端清理的依据，先补可用性检查**。① **文件在、哈希一致仍可能不可用（P1）**：空 CIF 能过打包、收包、验收，到结构解析才炸；与结构不匹配的 2×2 PAE 方阵能过「有效方阵」检查，ipSAE 一算就报错。`accept_check.py` 现在**实际解析结构**（复用核心 geometry 的 Biopython 入口，空文件 / 截断 → 「结构不可用」），并把 PAE 方阵维度与**结构的 token 数**（全链聚合物残基总数）核对（「PAE 维度不符」）——这两项 + 逐项配对共同构成**清理远端原件的门槛**（§2.7）。② **一份物理结果被两个协议重复认领（P1）**：同名同 seed 的 s05 + s1 清单行，包里只有一份结果，旧逻辑两边都算通过（2/2）。现在**每份结果只认领一次**，其余行明确报「归属冲突」并列出认领方；五元组相同的历史复跑行不受影响；冲突未解决不登记、不清理。③ **收包不核对清单与哈希覆盖（P2）**：文件在 `filelist.txt` 里但没有哈希行时，`sha256sum -c`（只核对哈希清单里有的条目）照样通过并转正。`recv_check.sh` 转正前做**三方核对**：清单 ↔ 哈希清单（每个应收文件有且只有一条校验记录，双向不许多）↔ 解包产物（无清单外文件、无软链）。④ **软链问题拖到收包端才暴露（P2）**：源端 CIF 是软链、目标没随包，解包后 SHA-256 才失败。`pack_results.sh` 现在在配对核对前检查软链：可解析的一律 `tar -h` 按实体入包（哈希与归档同样跟随软链、两端一致），悬空软链明确报错（新退出码 6）；收包产物里出现软链一律拒收。验证：`selftest_rc.py` 扩到 **75 项合成检查**（逐项验收 31 / 打包收包 33 / 端到端 11）+ docker 语义 8 项，全部通过；核心代码未改。**未实证 ⚠️**：真实 SSH / GPU 派单 / 容器停止——当前保留远端原件做小批试跑，验收全绿后再接自动清理。
- **v0.9.27**（2026-12-12）：**十七次复查修复（`remote-compute` 回传 / 验收 / 清理示例：4 个 P1 + 1 个 P2）**——针对 v0.9.26 新技能的复核：**架构保留**（执行层只管派单、冒烟、监控、回传、交接；引擎参数与筛选判据仍归各技能），修示例并补配套脚本 `scripts/`。① **回传漏掉 ipSAE 所需的 PAE（P1）**：旧示例只收 cif + summary，5 seed 复测 `cache --requests` 拒登 5/5，补回 `full_data` 后 5/5 登记。现在**派单前先定「必需产物清单」**（`summary` / `struct` / `ipsae` 三档，按引擎、协议、下游用途选）；`pack_results.sh` 打包前逐份核对配对的 `full_data`，缺了直接拒绝（退出码 4）——冒烟 job 就能在放量前发现「运行端没带 PAE 开关」（没带时无法事后补算，只能整批重跑）。② **传输测试通过但包里缺文件（P1）**：`tar | zstd` 管道吞掉 `tar` 的报错（清单含缺失文件时管道退出码与 `zstd -t` 均为 0，包内成员比清单少，本地复现）；绝对路径清单会把宿主机目录层级带进归档。改为输出根内相对清单 + `set -euo pipefail` + 清单内逐个 SHA-256，本机 `recv_check.sh` 走 `.part` → `zstd -t` → 解包 → `sha256sum -c`，全部通过才转正（截断 / 篡改 / 缺成员都确认不了）。③ **两类文件计数相等仍配错 seed（P1）**：新增 `accept_check.py`，按 `evaluation.jsonl` 的（引擎 × 协议 × 作业 × seed × sample）**逐项匹配**，分别列出缺失 / 额外 / 缺结构 / 缺 PAE；派发按 `requests.jsonl` 核对、整体交付按 `evaluation.jsonl` 汇总；缺 PAE 的依据**逐清单行**判定（清单行 `pae_required` / 场景 ipSAE 线 / `--require-pae`）。④ **清理范围偏宽（P1）**：不再按容器名前缀 `docker kill`（同项目多批次共用前缀会一起被杀，且默认 SIGKILL 跳过收尾）；派单时登记容器 ID / unit / 作业 ID，清理前核对归属，`docker stop -t` 优先。⑤ **启动与占卡按环境区分（P2）**：30 s 改为首次巡检时间，按冒烟冷启动窗口判异常；`systemd-run --user` 跨最后一次登出需 `Linger=yes`；调度器 / 裸机 / 容器三种环境的 GPU 归属规则分列。**附带实测**（本机 Docker 29.1.3，七种入口对照）：`docker stop` 的 SIGTERM 只送到容器 PID 1——入口 `exec <engine>` 或 `--init` 时 0.2 s 内写出收尾标记，隔着 shell 包装层则等满宽限期被 SIGKILL、收尾不执行。验证：新增 `scripts/selftest_rc.py`（合成数据 60 项 + 可选 docker 语义 8 项）全部通过并接入 CI；核心代码未改。**未实证 ⚠️**：真实 SSH / GPU 派单 / 断线恢复、Slurm GRES 规则、关闭 linger 后的登出行为——建议首跑挑一个需要 PAE 的真实尺寸作业走完「提交 → 回传 → `cache` → `label`」。
- **v0.9.26**（2026-12-11）：**新增自研技能 `remote-compute`（#49）——远端 GPU 服务器与本机后台长任务的执行层规范。** 起因：用户提出「远端预测时常出错，但也有很多成功经验，是否应该利用起来」。核查结论：插件内**没有独立的远端调用技能**，经验按事故散落在 `structure-prediction-analysis` §2.5、两个场景 playbook 与各项目 handoff——且多条**反复踩**（`pkill -f` 自匹配 5 次以上、`pgrep -f` 4 次以上、裸 `nohup &` 被会话 / 沙箱收割 4 次以上、对账 glob 层级与总量验收各三犯）。本版把约 20 份 handoff 的实踩记录（2026-09 → 2026-12，约 190 条带出处条目）去重整理为：**八条铁律**（不凭发射宣布完成 / 产物实数判完成 / 禁裸 nohup 且启动 30 s 证明在 GPU 上 / 禁 `pgrep -f`、`pkill -f` / 放量前 1 job 冒烟 / E1+E2 对账 / 收包必校验 / 跨会话以远端实测为准且让路要回执）；**八个执行阶段**（连接档案 → 传输 → 冒烟放量 → 派单与进程存活 → 判活判完成 → 保活让路 → 回传验收 → 清理），含三种拉起方式的适用对照（`systemd-run --user` / `setsid` / 前台快返回）与可复制的命令片段；**Agent 行为自律**（GLP1R「Agent 行为教训索引」五类失误全部与远端执行有关）；**经验回流机制**（新坑先进 handoff 再回流本技能；同一症状第二次出现升级为铁律）。配套 `references/troubleshooting.md`（约 100 行「症状 → 根因 → 处置 → 出处 → 复现次数」排错表，开头是复现次数排行）。边界：只管执行层——引擎参数留 `structure-prediction-analysis`，排期打标留 `protein-design-workflow`，两处已留指针；不注册 workflow stages，挂 `conventions.remote_execution`。主机地址 / 端口 / 密钥一律占位符，不进公开库。
- **v0.9.25**（2026-12-11）：**十六次复查修复（S1 晋级缺口 + 混用两处收尾）**——① **旧结果未被扫描时不再提前晋级（P1）**：完整性改从**清单统计**「未确认的旧式计划记录」（按建议：去除可由新版记录确认的同路径重复项后再计数）——此前只在扫描层遇到旧文件才记账，旧文件缺失或不在 `--results` 范围内时候选被误判 3/3 齐全、S1 两列 True（复现）；现在只要候选还有未确认记录，晋级列就留空，reason 注明「文件缺失或未纳入读取范围同样计入」。② **重复旧登记不再让 geometry 误报缺失（P2）**：缺失记录合成前按**已认领路径**去重——同一路径被带 seed 新版行确认读取后，指向同一文件的旧式行不再合成缺失记录（复现：新版 2 seed 清单 + 同路径旧清单 → 2/2 PENDING 缺 3 份）；子集口径下缺 seed 旧式行也无法确认归属，同样不合成。③ **同路径异哈希 = 登记冲突（P2）**：同一文件修改前后分别登记（同指纹、两个不同非空 summary 哈希）→ `reused_results` / `reuse_path_index` 显式报错要求选定一个有效版本（用最新登记重新生成清单），**与清单顺序无关**（复现：旧清单在前报错、新清单在前静默通过——按谁先谁留的哈希核验）。自检 [9] w 扩展三段（范围外旧文件 S1 留空 / 重复旧登记 geometry 无缺失 / 异哈希两序报错）。v0.9.24 全部确认：双登记顺序无关、geometry --seeds 跳过子集外损坏旧文件。
- **v0.9.24**（2026-12-11）：**十五次复查修复（新旧清单混用的两处 P1 + 一处 P2）**——① **同路径新旧重复登记不再取决于清单顺序（P1）**：同一路径在新旧清单都登记时，索引谁后写谁覆盖——旧清单在后 → 子集口径下被 unseeded 跳过 → 0 读数 INCOMPLETE；新清单在后 → 2 读数 PASS（复现：文件完好，交换两份 `--requests` 顺序即在两种结果间切换；geometry 读数同样 0↔2）。修复（按建议）：归属一致（指纹一致或旧清单不带指纹——None 不构成冲突证据）的重复记录**优先保留带 seed 的行**；双方都带指纹且不同才报真冲突。`reused_results` 的同路径去重同步带 seed 优先。② **被跳过的旧记录计入候选完整性（P1）**：完整协议 5 个计划结果中 3 条带 seed、2 条旧记录——跳过旧记录后候选被当成 3/3 齐全、两列 S1 晋级信号 True（复现）。修复（按建议）：unseeded 跳过按候选记账，候选仍有无法确认归属的计划记录 → 不判「批次齐全」——s05 标签照常（按已核验读数），**S1 晋级列留空**并在 reason 注明。③ **全旧清单 + `geometry --seeds` 不再核验子集外文件（P2）**：geometry 的真子集判定此前只比 seed 全集（全旧清单时为空 → 不收紧 → 全量核验，子集外文件损坏即退出）。修复（按建议）：与 label **共用同一套规则**——显式选 seed 且清单含缺 seed 旧式行时同样收紧，全旧清单的子集外文件不核验、不纳入。自检 [9] 新增 w（混用两序同果 + 混合清单 S1 留空 + 全旧清单 --seeds 篡改不中断）；v0.9.23 两项确认：2/2 不误报、旧清单子集跳过与提示。
- **v0.9.23**（2026-12-11）：**十四次复查修复（seed 子集口径的两处收尾）**——① **缺 seed 字段的旧清单在子集口径下不再纳入未经校验的 summary（P1）**：v0.9.22 把旧记录排除出哈希核验，但 `--results` 扫到同一路径时路径索引仍按登记行认领（复现：篡改 3 份有登记哈希的 summary，`label` 从 DROP 变 PASS 并给出 S1 晋级信号；同批文件用标准清单会被正确拒绝）。修复（按建议：从登记行确定 seed 再统一筛选 / 核验 / 认领）：`reuse_path_index` 保留**具体登记行**，`claim_scan_record` 在认领时按行的 seed 应用子集过滤——缺 seed 的旧记录无法确认归属 → 跳过并在 reason 提示重新 cache 登记；子集口径下不再回退到 seed 缺失行。**真子集判定**：正式阈值表总携带完整批次的 protocol.seeds，那不是子集——只有清单 seed 被 thr 排除、或 thr 按 seed 记账而清单含缺 seed 行时才收紧；thr 不带 seeds 的旧口径完全不受影响（legacy 清单照常核验参与，篡改仍拒绝）。② **子集评估不再把未选择的 seed 报成缺失（P2）**：expected 与 full_expected 分开记账——2/2 的子集不再显示 2/5 PENDING；reason 区分「本轮未选择」（列出未选 seed、非缺失）与「已选择但未返回」；**S1 晋级信号保留完整批次要求**：子集评估保留 s05 标签（小规模分诊）但 `s1_in_pool` / `s1_axis2_highconf` 留空，不会凭 2/5 的子集把候选推进 S1。自检 [9] u 断言更新（2/2 PASS + 无 S1 + 子集注记）、新增 v（旧清单子集跳过 + 提示重新登记 + 无子集口径篡改仍拒绝）；CLI [10] 子集段补 CSV 断言（n_expected_seeds=2、s1 列空）。v0.9.22 的标准清单子集复测全部确认（2 份计入、子集外损坏不中断、切回全量仍拦截）。
- **v0.9.22**（2026-12-11）：**十三次复查修复（seed 子集运行的统计与核验对齐）**——只选同一协议的 2 个 seed 时，输出实际纳入 2 份、控制台却显示「自动纳入 5 份」；其余 3 份中有文件被改动，子集评估也会退出。修复（按评审建议）：`reused_results` / `reused_result_inputs` / `reused_assets` 新增 `seeds` 过滤——哈希核验、文件纳入与 ipSAE 原料映射都限定到所选 seed（`label` 用阈值表的 protocol.seeds、`geometry` 用 `--seeds` / 协议 seeds；seed 缺失的旧式清单行在子集模式下排除）；CLI 两处统计调用同步传入，**「已自动纳入 N 份」只计实际纳入（已核验）的文件**。自检 [9] 新增 u（子集读数 2 份 + 子集外损坏不中断 + geometry 同口径）；CLI 端到端 [10] 扩展（thr 子集 + `--seeds 1000,1001`：退出码 0、「已自动纳入 2 份」、子集外 seed_1003 被篡改不拦截）。v0.9.21 全部确认：协议隔离（s1 改动不中断 s05，退出码 0、CSV/报告落盘、各计 5 份；label 从表头自动读协议同样通过；s1 自身评估正确拒绝）、缺失 seed 判断（合并清单 s05 5/5 PASS、s1 4/5 PENDING）。
- **v0.9.21**（2026-12-11）：**十二次复查修复（CLI 层收尾：统计与核验同口径）**——v0.9.20 的协议限定只落在核心函数，`label` / `geometry` 的「已复用文件数」统计仍各自对**全清单**核验一遍：指定 s05 后仅篡改 s1 的 summary，`label` 写完 CSV 才以退出码 1 退出、`geometry` 在写报告前退出；文件完好时统计也把实际纳入的 5 份报成 10 份。修复（评审给的最小修法，已在其临时副本验证）：两处统计调用传入当前协议（`label` 用解析后的协议、`geometry` 用 `--protocol`），CLI 统计与核心读取范围一致。**CLI 端到端回归（自检新增 [10]，subprocess 驱动 pdd.py）**：s1 summary 被改时 `label` / `geometry` 的 s05 评估退出码 0、stdout「已自动纳入 5 份」、CSV 与 geometry 报告落盘；s1 自己的评估仍被拦截（退出码非 0 +「内容已改变」）。覆盖退出码与输出文件（评审建议）。
- **v0.9.20**（2026-12-11）：**十一次复查修复（合并多协议的两处收尾）**——① **geometry 缺失 seed 按四元组记账（P1）**：`collect_records` 的 covered 集合从 (作业, seed) 扩为 **引擎 × 协议 × 作业 × seed**（复现：同一历史作业在 s05 与 s1 各计划 5 个 seed、s1 缺 1 个，合并清单且省略 `--protocol` 时 s1 被判成 4/4 PASS——s05 的结果把 s1 的缺失标记盖掉了；指定 `--protocol s1` 才正确显示 4/5 PENDING）——合并多协议做几何评估时，缺结果记录照常合成，尚未跑齐的候选不再被误判为通过。② **哈希核验限定选中的引擎与协议（P2）**：路径索引保留全清单（识别外来文件的职责不变），但 summary / PAE / 结构的哈希核验只对本次引擎与协议的复用文件执行（复现：合并清单明确指定 s05 后，仅篡改 s1 的 summary 或 PAE，`label` / `geometry` 仍报错退出）——其他协议的文件本就被归属规则跳过、不参与读数，其损坏不再中断本次评估；本协议内的损坏仍照常拒绝。自检 [9] 新增 s（跨协议缺失 → PENDING）/ t（其他协议损坏不中断 + 本协议仍拦截）两组回归；p / p2 断言随读取范围收紧更新。上轮三处修复全部经独立复测确认（新旧混用顺序无关、跨协议不顶替、双引擎不串读）。
- **v0.9.19**（2026-12-11）：**十次复查修复（结果归属统一 + 逐文件 PAE 校验，三处 P1）**——① **新旧缓存混用时 ipSAE 跳过改为逐文件判定（P1）**：此前按 (候选， seed) 记跳过标记，一份旧登记（只带 summary）的文件会把同 seed 的有效复跑一起「连坐」（复现：两批复跑一旧一新，旧批次在前 → 0 个可判 ipSAE seed → INCOMPLETE，交换顺序 → PASS）——现在只有登记时无原料的那份文件被跳过，同 seed 的有效读数照常计算，整个 seed 没有可算读数才按缺原料处理；部分参与的 seed 在 reason 注明，两种顺序标签一致。② **其他引擎 / 协议的已登记结果不顶替本轮作业（P1）**：结果文件一旦命中复用路径索引，就按**登记行**的引擎 / 协议归属——与本次评估不符直接跳过并注明，不再回退按作业名匹配本轮清单（复现：s05 新作业未返回时，合并同名同 seed 的 s1 历史清单 → 5 份 s1 结果被打成 s05 DROP）。③ **双引擎共用输出目录不再串读（P1）**：路径索引认领补上引擎核对（此前只查协议，orthogonal 的文件被标成 primary 混入读数；geometry 也多读 5 份）。②③ 落地为 `claim_scan_record` + `reuse_path_index`，`label` 与 `geometry` **共用同一套归属逻辑**（评审建议）。自检 [9] 新增 o2（新旧混用顺序无关）/ p2（跨协议顶替 → INCOMPLETE）/ q（跨引擎串读）三组回归。已确认项维持：完整登记的多批复跑合并正确、PAE 方阵内部非法值登记即拒、schedule 的补跑提示（仍需人工处理）。
- **v0.9.18**（2026-12-10）：**九次复查修复（合并多批历史结果的两处 P1 + 两处 P2）**——① **同名同 seed 的历史复跑不再被覆盖（P1）**：评估清单同四元组（引擎 × 协议 × 作业 × seed）的多行不再互相覆盖，多批复跑登记全部保留、按「同 seed 先取中位」合并（复现：两批各 5 份都进清单，`label` 只读其中一批；交换缓存传入顺序标签从 DROP 变 PASS）。② **跨协议清单合并按登记行认领（P1）**：复用文件按「协议 × 作业 × seed × 已登记路径」的路径索引直接认领；作业名 / seed 回退命中的复用行须核对本行的登记路径（复现：s05 打标混入同作业名的 s1 旧清单，s05 读数 5→10、PASS 变 REVIEW；`geometry` 同样按登记行认领，protocol 缺省时各协议各归各行）。③ **PAE 方阵逐元素核验（P2）**：登记时不再只看每行首元素——矩阵内部的字符串 / NaN 同样登记即拒。④ **旧缓存缺 PAE 的排期提示（P2）**：复用 seed 全部来自旧格式缓存且 ipSAE 门启用时，`schedule` 输出 `ipsae_rerun_hint`（decisions.csv 的 `ipsae_rerun_seeds` 列逐候选列出），不再 0 提交后到打标才发现 INCOMPLETE。自检 [9] 新增 o / p / r 三组回归 + h2 扩充（内部非法值）。
- **v0.9.17**（2026-12-10）：**八次复查修复（批量使用前的两处 P1 + 两处 P2）**——① **新场景模板恢复可解析（P1）**：模板 `gates.s05` 示例把 `min_seed_coverage` 真实行缩进到行内映射之下导致 YAML ParserError（GitHub `core-selftest` 模板检查失败；行内映射之下不能再跟真实键）——gates 块整体注释化，`min_seed_coverage` 移入 `geometry.ipsae`；自检 [2b] 补 YAML 解析校验，堵住「只正则不解析」的盲区。② **旧格式缓存不再绕过 ipSAE 校验（P1）**：只登记 summary 哈希的旧缓存（v0.9.15 及更早）复用时，磁盘上未经核验的 PAE 不再参与打标——`label` 按缺原料记 `no_registered_assets`（该轴 INCOMPLETE，ipTM 照常复用），`geometry` 同步剥离 full_data，重新 `cache` 登记后恢复参与（复现：保持清单与 summary 不动、只改 PAE，PASS 会被操纵成 DROP）。③ **登记核验 PAE 内容（P2）**：`cache` 不再只查文件存在——`{}` / 损坏 JSON / 非方阵在登记时即拒绝（`pae` / `token_pair_pae` 须为非空、行列一致的数值方阵；此前 5 份 full_data 全改成 `{}` 仍登记 5/5）。④ **两处合法输入不再导致打标失败（P2）**：复用原料的登记与解析路径比较前统一规范化（相对 `--results` 指向同一已登记文件不再误报「与登记不一致」）；`min_seed_coverage: null` 按默认 0.6 解释（不再 `float(None)` 崩溃）。自检 [9] 新增 h2 / l / m / n 四组回归。ipSAE 方向维持评审结论：max 做 MC4R–OpenDDE 二元辅助筛选、min 做双向分歧复核，命中率比较待流式实验数据。
- **v0.9.16**（2026-12-10）：**七次复查修复（ipSAE 专项）**——① **阈值表不再携带 ipSAE 线**：外部阈值表的裸 `s05_ipsae_*` 线曾跨体系 / 跨引擎泄漏（复现：MC4R 配置下，Mol-1 s3 表头 + OD 二元线 → Mol-1 三元被启用）；ipSAE 线只属于场景 `gates.s05.ipsae`（引擎 × 体系 × **口径**三重绑定，`check_thresholds` 对表内 ipSAE 键显式拒绝）。② **历史复用连同 ipSAE 原料核验**：ipSAE 门启用的引擎 × 体系，`cache` 登记时同时记录 PAE 与结构的路径 + sha256，复用时逐文件核验——改写 PAE（summary 与清单不动即可把 PASS 操纵成 DROP）、改名 / 删除原料文件、解析与登记不一致，一律拒绝打标。③ **PAE 覆盖下限** `geometry.ipsae.min_seed_coverage`（默认 0.6）：第二轴启用时，可判 seed 占比不足 → INCOMPLETE 且不给 S1 晋级信号（复现：5 seed 只有 1 个 PAE → PASS + LOW_SEEDS + s1_in_pool=True 同时出现）。④ **`min` 口径**：`geometry.ipsae.variant` 新增 min（双向取小）；`label` 并排输出 `ipsae_variant` 与 median_ipsae_max / asym / min（口径写进列名）——按评审建议，MC4R 维持 max 门线，min 与 min−max 差值先作两方向分歧候选的人工复核列，待命中率数据再评估立门；三元导出口径以列名为准。自检 [9] 全面扩充（口径绑定拒绝、表带线拒绝、覆盖下限、min 中位、原料登记 / 篡改 / 改名 / 删除）。
- **v0.9.15**（2026-12-10）：**PAE 政策——Mol-1 ≥5 seeds 的运行必须带 PAE 计算**——引擎新增两个声明字段：`pae_required_min_seeds`（阈值）与 `pae_run_flag`（运行端开关原文）。达到阈值的协议：① `schedule` 在 `requests.jsonl` 每行标注 `pae_required: true` + `pae_run_flag` 并在摘要提示运行端；`build-controls` 对 ≥阈值的对照同样标注并打印提示；② `cache --requests` 登记前用 `full_data_path`（不猜）核验每份结果都带 full_data PAE，**缺 PAE 拒绝登记**并提示带开关重跑；历史结果走的 `--inputs-glob` 模式只计数告警、不拒绝。MC4R / GLP1R / TNFR1 三个场景的 Mol-1（primary）均已声明阈值 5。配套：筛选端原有的「缺 PAE 不静默放行」（第二轴启用后 INCOMPLETE）保持为第二道防线。自检 [9] 新增 PAE 政策用例（5-seed 协议标注 + 缺 PAE 拒绝 + 带 PAE 通过 + inputs_glob 计数 + 3-seed 协议不启用）。
- **v0.9.14**（2026-12-10）：① **目录级 glob 旁混入非结果文件时不再扫空**（`results.scan_records`）：旧版只有 glob 一个文件都没命中才回退到 `**/summary_glob` 展开——作业目录旁落了一个汇总 CSV，`label` / `geometry` 就会扫出 0 条并把整批判成「无结果」；现在展开结果里有目录就展开子目录，非结果文件由布局正则过滤。② MC4R **三元 ipSAE 全量普查**（OD，只报告、不设门）记入场景说明：pN162 0.662、α-MSH 0.388、setmelanotide 0.351、SHU9119 0.021（同一批的 ipTM 却都在 0.93–0.95，无区分力）；RFD4 三元 c35 0.735 / c44 0.589 / c34 0.191；早期设计集 19 个三元作业（99 份）全部为 0（ipTM 0.59–0.67）。三元仍不设门（无同型阴性；读数是位置置信度，不是激动 / 拮抗）。自检 [8] 增加该 glob 用例。
- **v0.9.13**（2026-12-10）：**ipSAE 第二轴正式接入 MC4R（按「引擎 × 体系」标定）**——① 核心的 ipSAE 门线改为按 `gates.s05.ipsae.<engine_key>.<assembly>` 分别配置：同一引擎的二元 / 三元复合物、不同引擎之间 PAE 分布都不同，一条线只对标定时的那个组合生效；`label` 按行所属体系解析，没给线的组合只报告不判门。不分引擎的简写 `ipsae_discard / ipsae_review` 保留，优先级：阈值表 → 引擎 × 体系 → 简写。② **堵住 v0.9.12 的一个隐患**：调度（近门 / 晋级补种子）复用了含 ipSAE 键的门名表，配置里把 `near_gate` 写成 `s05_ipsae_discard` 会被放行、然后拿 ipSAE 线去比 ipTM 中位数；现在 `validate` 与运行期都拒绝（`SCHEDULING_GATE_KEYS`），调度表也不再带 ipSAE 线。③ 语义校验：ipSAE 线引用的引擎 / 体系必须已声明、弃置线须小于复核线。④ **MC4R 启用 OpenDDE × 二元**：门线 0.150 / 0.453 由真实数据按 S0.0 同一分位规则派生（背景 = 带 PAE 的 OD 二元设计池 64 个：RFD4 复核池 46 + S1 正交 100s 池 18，设计级取 seed 中位；阳性 pN162 0.544、三个阴性 ≤ 0.039，分离度通过）；在真实 S1 OD 100s 结果（18 候选 × 100 seeds）上 PASS 2 / REVIEW 1 / DROP 15，与独立脚本逐值一致。**Mol-1 与三元只报告**：核查发现 MC4R 的 Mol-1 历史批次（背景 6100 份 + 对照 15 份）全部没有 full_data PAE，启用须以 `--need_atom_confidence true` 补跑对照与背景后定线（步骤写入场景 README）；三元因 pN162 表位不同、无同型阴性而不设门。⑤ 自检：[2] 扩到 19 项（ipSAE 线的引擎 / 体系 / 线序 + 调度隔离）；[9] 增加按引擎 × 体系的解析与不串用断言。MC4R 流程图同步。
- **v0.9.12**（2026-12-09）：**新增接口置信度 ipSAE（可选的 S0.5 第二轴）**——① 核心内置官方 `ipsae.py`（Dunbrack Lab，MIT 许可，与上游逐字节一致）并在进程内**原样执行**（`vendor/ipsae.py` + `pdd_core/ipsae.py`），**不重写公式**；只做键名适配（Mol-1 / OpenDDE `token_pair_pae`、AF3 `pae`）、临时目录执行与主表解析，口径固定 PAE 10 / 距离 10。② **任一轴越线即降级**：`gates.s05.ipsae_discard` / `ipsae_review` 给了即启用，`label` 取 ipTM 轴与 ipSAE 轴中较差的标签，新列 `median_ipsae` / `s05_iptm` / `ipsae` / `n_ipsae_seeds` / `ipsae_missing_seeds` 保留各轴判定与缺读数明细；**缺 PAE 不静默放行**——第二轴启用后一份读数都没有 → INCOMPLETE，部分 seed 缺读数 → 用其余 seed 判并注明。③ `geometry.criteria.min_ipsae` 作结构级判据（缺 PAE → INCOMPLETE）；`geometry.ipsae.report` 只报告模式不改变任何标签；口径 `variant` 可选 max（双向取大）/ asym（binder→target）。④ PAE 文件定位不猜：带样本编号的记录只认自己的 full_data，**不拿同目录别的样本的 PAE 顶替**（对拍时抓到的隐患）；实验室 AF3 布局用 `results.full_data_glob` 指定。⑤ 两个案例默认**只开报告、不设门线**（不改任何生产门值）；门线须按引擎各自标定——跨引擎绝对值不可比，`calibrate` 不派生 ipSAE 线。⑥ 对拍：合成数据与官方 CLI 子进程、常数 PAE 闭式解逐值一致；两个真实项目的既有官方产物（Mol-1 20 seeds 基线、AF3 630 个样本）逐值一致、偏差 0。自检新增 [9]（共 11 组）。
- **v0.9.11**（2026-12-09）：六次复查修复——① **同名多 seed 的历史作业可以评估**：经 `cache --inputs-glob` 登记的历史作业（如一份输入 JSON 的 `modelSeeds` 含 100 个 seed）一个作业名下有多个 seed、指纹逐 seed 不同，旧版清单按作业名索引、把这种合法情形判成「同一作业对应多个指纹」并拒绝整份清单。现在 `label` / `geometry` 的清单索引是**引擎 / 协议 / 作业名 / seed 四元组**，按 seed 逐条认领；只有同一四元组对应不同输入指纹才拒绝。② **历史复用只认登记过的文件**：复用作业的结果只从 `evaluation.jsonl` 复用行的 `result_path` 读取；`--results` / `--root` 范围里出现同名同 seed 但未登记的文件（别的目录里多扫到一份）不再混入——此前会把 0.80/PASS 稀释成 0.475/REVIEW，删掉已登记文件后还会被未登记文件顶替、仍显示 5/5。现在未登记文件计入新列 `n_unregistered` 并忽略；已登记文件缺失沿用缺跑判定（PENDING + `missing_seeds`）。`geometry` 的已覆盖集合同步改为 (作业, seed) 粒度，多 seed 作业缺的 seed 会合成缺结果记录。③ **CIF 完整编号匹配**：结构匹配从「文件名含 sample_N」改为提取整个编号转整数比较——sample 1 缺 CIF、目录里有 sample 10 的 CIF 时不再把 10 配给 1（主要影响历史 `--all-samples` 诊断；三处真实布局复核不受影响）；summary 不带编号而目录里只有带编号 CIF 时不猜。自检新增 [6d]。
- **v0.9.10**（2026-12-09）：**协议固定 s×1 硬约束**——① schema 把 `protocols.*.samples` 约束为 `maximum=1`：sample 是伪重复（同 seed 共享 featurization，仅重掷扩散噪声；ICC 实证见 SKILL.md §7），`samples > 1` 直接校验失败，历史 5×5 那类批次不会再产生；此前 schema 只要求 `minimum: 1`，没有拦住。② 核心读取固定取 sample 0（引擎按 `ranking_score` 降序落盘，sample 0 即该 seed 最优样本，真实 OD 三元 5/5 个 seed 验证一致）；`geometry --all-samples` 明确为「同 seed 内姿态一致性」诊断，不把 sample 当独立观测。③ MC4R 措辞更正：「25 样本」改为「5 seeds × 5 samples，有效 seed n=5」；`25/32` 是接触残基数（32 个实验接触残基复现 25 个），与样本数无关、保持不变；scenario 写明后续所有运行（含 OD 三元）一律 s×1，历史 5×5 批不重跑、按 seed 聚合即等价。④ 自检新增 [2b]：四个场景协议全部 s×1。
- **v0.9.9**（2026-12-09）：五次复查修复——① **历史缓存复用后打标不再漏算已复用的 seed**：`schedule` 额外输出**完整评估清单** `evaluation.jsonl`（已复用的历史作业 + 新提交作业；复用行带登记时核验过的 `result_path` / `result_sha256`），现有提交清单 `requests.jsonl` 继续供运行端派单与 `cache` 登记。`label` / `geometry` 按评估清单自动把历史复用结果纳入读取（历史目录不在 `--results` / `--root` 范围内也不漏算；内容与登记时不一致则拒绝，文件已不在则按缺结果处理），并与扫描范围重叠的同一文件只收一次。此前补种子轮只拿提交清单打标，会把复用的 seed 漏掉（目标 5 个、复用 1 个、提交 4 个 → 4/4）。② **多样本几何不再读错结构**：Mol-1 / OpenDDE 把多个 sample 的 summary 与 CIF 放在同一目录，旧版在找不到本样本 CIF 时回退到目录里第一个 CIF，把 sample 0 的结构分配给 sample 1；现在按**完整样本编号**匹配，找不到就把结构留空，该样本进入 INCOMPLETE（计入通过率分母），`--all-samples` 分析不再被污染；AF3 的单样本目录（CIF 文件名不带编号）照常读取。有 summary 但缺结构的记录一律保留，不静默跳过。自检扩到 10 组。
- **v0.9.8**（2026-12-09）：四次复查修复——① **结果归属四重核对**：`label`/`geometry` 按引擎、协议、作业名、**seed** 核对结果——目录里的 seed 必须等于清单中该作业的 seed；放错目录的结果（如把 seed 1001 的输出塞进 seed 1000 的作业目录）不认领，计入 `n_misplaced` 并注明「放错目录，已忽略」，该 seed 仍按缺结果处理，不再凑成 PASS。`geometry --protocol` 只认该协议的清单作业，同 seed 的其他协议记录不再混入。② **PENDING / INCOMPLETE 不给 S1 晋级信号**：两行的 `s1_in_pool` 与 `s1_axis2_highconf` 一律置空，`median_iptm` 保留供查看——下游只筛 s1 列不会提前推进未完成候选。③ **重叠 `--results` 去重**：多个 glob 命中同一结果文件时按规范化路径只计一次（旧版 0.20/0.90 两次读数加重叠路径会变成 0.90/PASS）；来自不同文件的独立重复测量照常保留。
- **v0.9.7**（2026-12-09）：三次复查修复——① **缺跑结果不再漏判**：`label`/`geometry` 用请求清单核对预期 seed 集合，排了多个 seed 只返回一部分 → **PENDING**（补跑未齐，不下结论；`missing_seeds` 列出缺的 seed）；首轮单 seed 分诊保留。几何侧连 summary 都缺的作业合成记录进入 INCOMPLETE，不再从报告中消失；整批无记录时返回 1 并用空表覆盖旧几何报告。② **调度与打标共用「同 seed 先取中位，再对 seed 取中位」**：一个 seed 重复跑 3 次 0.90、另两个各 0.20 → 0.20（旧版 `schedule` 对 5 次读数取中位得 0.90 误判晋级）；重复次数只记录在 `n_cached`。③ **显式空清单 ≠ 省略 `--requests`**：全部命中缓存会生成空 `requests.jsonl`，旧版空清单退回按作业名扫描目录中的其他作业；现在只报告「无计划作业」。④ 缓存结果路径规范化（登记写绝对路径、加载先 abspath 再比对），同一结果以相对/绝对两种形式登记不再绕过跨缓存来源冲突检查。
- **v0.9.6**（2026-12-09）：二次复查修复——① 打标/几何按「候选 × **输入指纹**」归并：同一候选 ID 改过输入后重新排期 = 两个输入版本，**分别输出**并告警（旧版混用两轮清单会把 0.90/PASS 与 0.20/DROP 合成 0.55/REVIEW）；只传一版清单 = 选定该版本。② 双引擎共用一份计划时可分别登记缓存：登记器只处理清单中本次引擎/协议的行，用该作业自己的引擎重算指纹（旧版用当前引擎重算另一引擎作业，误报「计划后已改变」）。③ 缺结果不再漏报：清单即预期结果集合，已排期无结果 → INCOMPLETE；整批无匹配结果 rc=1 且 `--csv` 只写表头覆盖旧文件；几何通过率以全部样本为分母（解析失败计入、不计为通过），1 PASS + 1 解析失败 → INCOMPLETE。④ 跨缓存来源冲突拒绝：同一结果被登记给两个输入指纹时 `load_cache` 报错；`--inputs-glob` 模式标注「调用方须保证输入即当时实际运行」。⑤ AF3 v2 路径模式（备用）写绝对路径 + `pairedMsa: ""` 显式禁用；v1 inline 仍为当前入口。⑥ 更正历史结果迁移口径：重新 schedule 生成带指纹的新作业名，旧输出须用 `--inputs-glob` 指向当时原始输入登记。自检扩到 9 组。
- **v0.9.5**（2026-12-09）：功能评估修复——① AF3 MSA 兼容：v1 `unpairedMsa` 写 A3M 正文（旧版误写路径），v2 可切 `msa_delivery: path`；落盘校验按字段类型分支；缓存指纹按 MSA **正文**哈希（format_version 2，内联/路径同内容同身份）。② 跨轮次汇总：`label`/`geometry --requests` 按候选 × 引擎 × 协议 × 体系归并首轮与补跑，seed 为统计单位（旧版按作业名把 5 个 seed 打成 5 条标签）。③ 缓存归属：作业名携带输入指纹短标识；一份结果只能登记给一个输入；同名同 seed 多输入拒绝；计划后改输入拒绝。④ 阈值表状态与接受：`status=ready/provisional`、`accepted`；临时表不得驱动补种子或打标；NaN 门值/读数拒绝；几何三态 PASS/FAIL/INCOMPLETE（缺必需读数不静默放行）；`schedule` 可直接读场景正式门。⑤ 对照 seeds 按协议绑定（`seed_list_protocols` / `seed_list_by_protocol`），`calibrate` 不再预过滤丢掉对照自定义 seed。⑥ 三案例同步：GLP1R 对照 AF3 侧取协议 100 seeds、s1 调度显式关闭、主线改为专利代表序列复核与跨引擎比较；TNFR1 晋级读 `gates.s05` 正式门、分布表仅诊断；MC4R 增验证状态总览。⑦ 核心自检扩到 8 组并接入 GitHub Actions；双语 README 补依赖/自检/外部资产说明。
- **v0.9.4**（2026-12-08）：GitHub 交付前审查修复——缓存输入与结果绑定校验（计划后改动输入拒绝登记）、候选 ID 规范化碰撞拒绝、阈值表协议/引擎口径校验、`iptm` 非数值拒绝、`validate` 非严格错误路径与占位符友好报错；模板/TNFR1 基线/workflow 阶段口径对齐。公开仓库不含三个案例的 `sequences/`。
- **v0.9.3**（2026-12-08）：protein-design-workflow 完成场景化核心与 MC4R/GLP1R/TNFR1 三个案例；新增提交前序列去重、完整输入缓存复用、近门/晋级按需补种子；S3 几何硬门与 RFD4 场景 playbook 迁入场景目录。
- **v0.9.2**（2026-12-08）：S0.5 曾短暂统一为固定 5 seeds（已被 v0.9.3 按需补种子取代）；保留提交前去重与完整输入+seed 缓存复用。
- **v0.9.1**（2026-12-08）：新增 `schedule` / `cache` 两个核心命令与完整输入指纹（含 MSA 内容 SHA256）；三案例接入按需补种子（GLP1R 仅启用去重与复用）。
- **v0.9.0**（2026-12-08）：核心与场景解耦——`core/` + `scenarios/`，新增 `_template` 与三案例配置，S3 几何硬门与场景 playbook 迁出通用技能。
- **v0.8.0**（2026-11-24）：第 48 技能 affinity-maturation（TNFR1 战役固化）；执行期防线 E1-E4；Germinal relax 能量主口径（pack-only 废弃、4 观测均值+方差分层）；pre-commit/CI/进度图钩子链。

- **0.7.0** (2026-11-12)：periodic-review 深化为五层回顾——新增日层（daily_audit 可移植三件套 v1.1：--since-days 时间窗 / BLAST 无表头 TSV 假阳治理 / 同文件去重）、月/季/年程序、新会话冷启动协议；README 对账补登记（bizard / cognitive-profile / research-dream 入列，版本史 0.5-0.6 补录）。
- **0.6.0** (2026-10-19)：新增 project-viz（#47，Mermaid 进度/管线可视化 + pre-commit 进度图自动刷新钩子）。
- **0.5.0** (2026-10-08)：收编 bizard（openbiox/Bizard，CC-BY-NC，798 例生物医学图表集）；2026-10-15 periodic-review（#46，跨项目周期性回顾）入列沿此版本。
- **0.4.0** (2026-09-20)：新增 skill-manager 技能生命周期管理模块（半自动生成→对比三选一→台账+审计，单个/批量双模式，48 项技能全部入账）。
- **0.3.0** (2026-09-20)：收编 nature-skills 全部 20 项（description 双语化）；新增多 IDE/桌面 agent 适配器 `install.sh`；移除平台绑定的 world-threads-entry。
- **0.2.0** (2026-09-20)：收编科研全链路 20 项技能（4 项加边界声明），workflow.yaml 注册 6 个全链路阶段。
- **0.1.1** (2026-09-20)：数据采集板块（通用库+抗体-抗原库+SAbDab2 本地缓存）；ANARCII 编号规范；内网地址脱敏。
- **0.1.0** (2026-09-20)：初版骨架，4 技能+工作流配置+扩展模板。

## 许可

插件自研部分仅供科研使用。收编部分沿用其原始许可（nature-skills 为 Apache-2.0，其余按各自发布条款；上游署名保留于各技能目录内）。引用本插件协议时请同时引用对应上游工具与数据库（见致谢表）。

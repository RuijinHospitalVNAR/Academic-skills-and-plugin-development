# 蛋白质药物设计与科研全链路技能插件 (protein-drug-design)

[English](README_EN.md) | 简体中文

蛋白质药物设计**全链路**技能插件（v0.10.1，**50 项技能**）：

- **计算主线**（7 项自研技能）：**序列/结构鉴定 → 靶点热点与功能选择性分析（可选）→ AI 结构预测与批量分析 → 分子动力学验证 → 结合能与机制深化 → 亲和力成熟**；外加跨引擎的**远端 / 后台长任务执行层**（remote-compute）
- **管理与元技能**（5 项）：skill-manager、periodic-review、project-viz、cognitive-profile、research-dream
- **全链路扩展**（38 项收编技能）：文献调研 → 研究构思 → 采集前实验设计与预注册 → 采集后统计分析 → 学术写作 → 论文审查 → 成果展示（PPT/视频/科研配图/专利草稿/实验日志）

## 目录结构

```text
protein-drug-design-plugin/
├── .trae-plugin/plugin.json          # 插件清单（入口声明）
├── workflow.yaml                     # 工作流编排配置（13 阶段/数据契约/扩展点）
├── install.sh                        # 多 IDE / 桌面 agent 安装适配器
├── data/                             # 技能台账 + 只追加审计日志（skill-manager 产物）
├── templates/skill-template/         # 新技能骨架模板（扩展入口）
└── skills/                           # 50 项技能（含 skill-manager 自管理）
    ├── (计算主线 7 项)               # seq-struct-analysis / structure-prediction-analysis / target-hotspot-analysis /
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

### 计算主线（自研 7 项）

| 技能 | 内容 | 实证来源 |
|---|---|---|
| **seq-struct-analysis** | 家族鉴定三步定案法（BLAST/Jackhmmer/MMseqs2 + Foldseek/TM-align）；数据采集（NCBI/UniProt/RCSB/AFDB + **SAbDab2 本地缓存**/CoVAbDab/OAS/IMGT/IEDB）；抗体编号（**ANARCII transformer 优先，VNAR 必用 `-t vnar`**）；MEME motif 发现 | 290aa 未知蛋白→α/β水解酶定案全流程 |
| **structure-prediction-analysis** | AF3/Protenix/OpenDDE 批量推理（MSA 先行+多卡 round-robin+传输瘦身）；双轴四象限结果分析（含 targeted epitope 与膜侧判定） | MC2R/MC4R VNAR 项目（151 候选×100 seeds） |
| **[target-hotspot-analysis](skills/target-hotspot-analysis/SKILL.md)** | 靶点接触、突变对照、构象与亚型选择性。可选阶段 3a，保留反例和未决项 | MC4R 的 13 套结构及 144 条突变记录 |
| **md-simulation-workflow** | AMBER 全流程（BCC/RESP 参数化→tleap 三道守卫→平衡生产→cpptraj）；收敛双判据（核心区 RMSD+块平均 SEM）；五引擎对比；CpHMD/QM/MM/MM-GBSA 口径 | A9 尿酸酶 + 48 体系 500-769ns |
| **protein-design-workflow** | 任务路由、13 阶段数据契约、算力排期基线、场景配置层与扩展接入 | 编排层设计 + MC4R/GLP1R/TNFR1 场景化 |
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
          ├─[3a 可选 · target-hotspot-analysis]──> 位点证据 / 反例 / 待验证约束（只注释，不改判据）
          └──[md-simulation-workflow]──> prmtop(守卫) ──> 轨迹+收敛 ──> ΔG±SEM/机制
                └─[statistical-validation]─[writing]─[review]─[presentation]
```

13 个阶段的完整契约见 [workflow.yaml](workflow.yaml)（阶段 3a `target-hotspots` 为可选，不参与晋级或缓存裁决）。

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
- **自检入口**：`python3 skills/protein-design-workflow/core/pdd.py selftest`——[1]–[10] 共 19 组回归用例只用合成场景
  （含 [6b]–[6i] 缓存归属 / 替代关系 / 身份核实 / 物理文件身份等子组），**不需要任何外部资产**（只用合成场景与仓库自带的
  `scenario.yaml`，不读序列/MSA/结构）；`python3 skills/remote-compute/scripts/selftest_rc.py`——remote-compute 配套脚本
  153 项（逐项验收 108 / 打包收包 34 / 端到端 11，合成数据）；`target-hotspot-analysis` 自带 11 个单元测试
  （`python -m unittest discover -s skills/target-hotspot-analysis/tests`，离线示例只需标准库，坐标模式需 gemmi + numpy）。
  GitHub Actions（`.github/workflows/core-selftest.yml`）在 push/PR 时跑同一入口（Python 3.10/3.12 矩阵）并跑上述全部
  自检，同时检查公开仓库不含案例 `sequences/`、干净克隆对真实场景报缺资产、模板按设计在 id 处失败。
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

- **v0.11.0（2026-12-30）**：多插件架构拆分——本插件聚焦蛋白药物设计与靶点发现（19 项技能，<4 MB）；论文写作/审稿/意见回复/国自然基金拆出至同仓库 [`academic-writing-plugin`](../academic-writing-plugin/)；技能开发治理拆出至 [`skill-dev-plugin`](../skill-dev-plugin/)；科研绘图/PPT/动画迁入姐妹仓库 [`Scientific-Figure-Skills`](https://github.com/RuijinHospitalVNAR/Scientific-Figure-Skills)。
- 完整历史版本记录（v0.1.0 – v0.10.1）见 **[`CHANGELOG.md`](CHANGELOG.md)**。

## 许可

插件自研部分仅供科研使用。收编部分沿用其原始许可（nature-skills 为 Apache-2.0，其余按各自发布条款；上游署名保留于各技能目录内）。引用本插件协议时请同时引用对应上游工具与数据库（见致谢表）。

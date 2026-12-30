# Academic Skills & Plugin Development

[English](README_EN.md) | 简体中文

面向生物医学科研、蛋白质药物设计、学术论文发表与 Agent 技能治理的**多插件开源仓库**。按科研心智与工作阶段拆分为高内聚的独立插件，支持**按需单装或组合安装**，避免无关技能抢触发与上下文膨胀。

---

## 插件全家桶（按需选装）

| 插件 | 仓库位置 | 技能数 | 核心定位与适用场景 |
|---|---|---:|---|
| **[`protein-drug-design-plugin`](protein-drug-design-plugin/)** | 本仓库 | **19** | **蛋白药物设计与靶点发现**：靶点文献情报与假设构思 → 靶点热点与亚型选择性 → 序列/结构鉴定 → AI 结构预测（Mol-1/OpenDDE/Protenix）→ AMBER MD 与结合能 → 亲和力成熟 → 实验设计与统计验证 + 远端 GPU 长任务执行层与研发管理 |
| **[`academic-writing-plugin`](academic-writing-plugin/)** | 本仓库 | **18** | **学术论文与基金写作发表**：精读与 PaperCard → 文章组织与撰写 → 英文润色与中文去 AI 味 → 统计/数据合规 → 引文真伪核查与投稿体检 → 模拟顶刊审稿与学位论文审计 → Point-by-Point 意见回复 → **国自然（NSFC）基金辅导/双轨诊断/模拟函评**与专利转化 |
| **[`skill-dev-plugin`](skill-dev-plugin/)** | 本仓库 | **4** | **Agent Skills & MCP 开发治理**：科研 Skill/MCP 生态发现（`find-science-skills`）→ 技能生命周期查重/台账/审计（`skill-manager`）→ Skill 与 MCP 质量评审（`skill-criticagent` / `mcp-criticagent`） |
| **[`Scientific-Figure-Skills`](https://github.com/RuijinHospitalVNAR/Scientific-Figure-Skills)** | 姐妹仓库 | 独立维护 | **科研视觉、绘图与演示**（去芜存菁整合）：自研出版级数据图/生信图/机制图/2D 组图（`draw-nature-figures`）+ 学术 PPT 构建（`visual-deck-builder` / `paper2ppt` / `image2ppt`）+ 选图参考（`bizard`）+ 动态演示（`manim-agent`） |

> 已归档的低频/强外部依赖技能（`giiisp-paper-search-apis`、`practical-course-producer`）见 [`archive/`](archive/)。

---

## 快速安装

### 方式一：零命令让 AI Agent 帮你安装（推荐）

不想敲命令？把下面这段提示词**直接复制给你的 AI 助手**（支持 **Claude Code / Trae / Trae CN / Google Antigravity / Codex CLI / Cursor / Windsurf / OpenCode / OpenClaw**），只需改一下第 1 行你想装的插件名：

```text
请帮我安装 RuijinHospitalVNAR 的科研技能插件，我要安装的插件是：protein-drug-design、academic-writing（可按需改为 all 或加上 skill-dev）。
请按以下步骤严格执行，每步完成后向我简短汇报：
1. 克隆或更新仓库到 /tmp/academic-skills-repo（若不可写则用 ~/.academic-skills-repo）：
   git clone --depth 1 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git /tmp/academic-skills-repo
2. 自动识别你当前所处的 Agent 环境对应的安装目标：
   - Claude Code -> claude
   - Trae / Trae CN -> trae
   - Google Antigravity -> antigravity
   - OpenAI Codex CLI -> codex
   - Cursor -> cursor
   - Windsurf -> windsurf
   - OpenCode -> opencode
   - OpenClaw / 其他 -> generic
3. 运行顶层安装器：
   bash /tmp/academic-skills-repo/install.sh <target> protein-drug-design academic-writing
4. 验证目标技能目录下已出现核心技能（如 protein-design-workflow、target-hotspot-analysis、writing-workflow、nsfc-grant-writer）。
5. 汇报安装的技能总数、安装目录，以及是否需要重启会话或追加 Rules 指向行。
```

> 更多面向各 Agent 的专版提示词（含**跨仓库联动安装 `Scientific-Figure-Skills`**、开发者 `--symlink` 模式）请见 **[`AGENT_INSTALL.md`](AGENT_INSTALL.md)**。

---

### 方式二：命令行一键安装

```bash
git clone https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git
cd Academic-skills-and-plugin-development

# 查看支持的所有 Agent 目标与插件清单
bash install.sh list

# 按需安装单个或多个插件
bash install.sh claude protein-drug-design
bash install.sh trae protein-drug-design academic-writing
bash install.sh antigravity all

# 开发者模式（软链接，后续 git pull 即刻同步更新）
bash install.sh claude all --symlink
```

每个插件目录内仍保留独立的 `install.sh`（如 `cd protein-drug-design-plugin && bash install.sh trae`），与历史用法 100% 兼容。

---

## 仓库结构

```text
Academic-skills-and-plugin-development/
├── install.sh                      # 顶层统一安装器（9 类 Agent × 按插件选装 × --symlink）
├── README.md / README_EN.md        # 多插件总览与快速入口
├── AGENT_INSTALL.md                # 面向各主流 AI Agent 的零命令安装提示词手册
├── protein-drug-design-plugin/     # 插件 1：蛋白药物设计与靶点发现（19 技能）
├── academic-writing-plugin/        # 插件 2：学术论文与国自然基金写作发表（18 技能）
├── skill-dev-plugin/               # 插件 3：Agent Skills & MCP 开发治理（4 技能）
├── archive/                        # 已归档低频技能（不随默认安装）
├── scripts/                        # 仓库维护与校验（plugin-lint.py、secret-scan.py）
└── .github/workflows/              # CI：core-selftest + plugin-lint + secret-scan
```

## 质量保障与 CI

- **核心计算自测**（[`.github/workflows/core-selftest.yml`](.github/workflows/core-selftest.yml)）：覆盖 `protein-design-workflow/core`、`target-hotspot-analysis`、`remote-compute` 全套离线回归测试。
- **插件全局 Lint**（[`.github/workflows/plugin-lint.yml`](.github/workflows/plugin-lint.yml)）：校验全部 3 个插件的 `SKILL.md` frontmatter 规范、跨技能相对链接有效性、`plugin.json` 与磁盘一致性、全仓 Python 语法编译。
- **密钥泄露扫描**（[`.github/workflows/secret-scan.yml`](.github/workflows/secret-scan.yml)）：防私钥、Token 与真实项目未公开序列进入公开仓库。

## 许可

自研插件与脚本供科研使用；收编的开源技能沿用各自原始许可证（详见各插件内 `README.md` 与技能目录说明）。

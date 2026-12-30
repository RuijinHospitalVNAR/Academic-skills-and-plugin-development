# 面向各 AI Agent 的零命令安装提示词手册 (AGENT_INSTALL.md)

不想手动敲命令？根据你正在使用的 AI 助手，复制对应的提示词发给它，它会自动完成克隆、选装插件、校验核心技能并告知生效方式。

---

## 选装指南（按你的工作场景决定装哪几个）

| 使用场景 | 推荐插件组合 |
|---|---|
| **蛋白药物设计 / 靶点调研 / 结构预测 / MD / 湿实验统计** | `protein-drug-design` |
| **写论文 / 润色去 AI 味 / 引文核查 / 模拟审稿 / 回复审稿人 / 国自然基金** | `academic-writing` |
| **科研计算 + 论文发表全套（最常用）** | `protein-drug-design academic-writing` |
| **开发、评测、管理自己的 Agent Skills 与 MCP** | `skill-dev` |
| **出版级科研绘图 + 学术 PPT + Manim 动画** | 姐妹仓库 `Scientific-Figure-Skills`（见下文联动 Prompt） |

---

## 1. 通用自适应 Prompt（适合任何 Agent：自动识别工具）

```text
请帮我安装 RuijinHospitalVNAR 的科研插件，本次需要安装：<请保留你要的：protein-drug-design / academic-writing / skill-dev / all>。
请按以下 5 步执行，每步完成后简短汇报：
1. 克隆仓库到 /tmp/academic-skills-repo（若 /tmp 不可写改用 ~/.academic-skills-repo；如已存在则先 git pull）：
   git clone --depth 1 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git /tmp/academic-skills-repo
2. 判断你自身对应的安装目标：
   - Claude Code -> claude
   - Trae / Trae CN -> trae
   - Google Antigravity -> antigravity
   - OpenAI Codex CLI -> codex
   - Cursor -> cursor
   - Windsurf -> windsurf
   - OpenCode -> opencode
   - OpenClaw / 其他 -> generic
3. 执行统一安装器：
   bash /tmp/academic-skills-repo/install.sh <target> <所选插件名>
4. 核验目标目录存在对应核心技能的 SKILL.md（蛋白设计核验 protein-design-workflow、target-hotspot-analysis；学术写作核验 writing-workflow、nsfc-grant-writer；技能开发核验 skill-manager）。
5. 汇报：安装了哪些插件、共多少项技能、目标路径、以及是否需要重启会话。若输出了 Cursor/Windsurf 的 Rules 提示行，请原文转告我。
```

---

## 2. 主流 Agent 专版 Prompt（精准开箱即用）

### Claude Code (`~/.claude/skills`)
```text
帮我把 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development 克隆到 ~/.local/src/academic-skills-plugins（若已存在则 git pull），然后执行：
bash ~/.local/src/academic-skills-plugins/install.sh claude protein-drug-design academic-writing
（如果你希望后续 git pull 自动生效，请在命令末尾加上 --symlink）。
完成后列出 ~/.claude/skills 中新装入的技能数量，并确认 protein-design-workflow 和 writing-workflow 可被读取。
```

### Trae / Trae CN (`~/.trae-cn/skills` 或 `~/.trae/skills`)
```text
请帮我安装 RuijinHospitalVNAR 的科研技能插件（protein-drug-design 和 academic-writing）：
1. 克隆 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git 到 /tmp/academic-skills-repo；
2. 运行 bash /tmp/academic-skills-repo/install.sh trae protein-drug-design academic-writing；
3. 检查目标目录下是否已存在 target-hotspot-analysis、remote-compute、nsfc-grant-writer、nature-reviewer；
4. 告诉我安装结果和目标路径，提醒我重启 Trae 会话生效。
```

### Google Antigravity (`~/.gemini/antigravity/skills`)
```text
请帮我从 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development 安装插件 protein-drug-design 和 academic-writing：
1. 克隆仓库到 ~/.local/src/academic-skills-plugins（或 /tmp/academic-skills-repo）；
2. 运行 bash <repo>/install.sh antigravity protein-drug-design academic-writing；
3. 校验 ~/.gemini/antigravity/skills 下核心 SKILL.md 齐全，并汇报安装的技能列表。
```

### OpenAI Codex CLI (`$CODEX_HOME/skills` 或 `~/.codex/skills`)
```text
Clone https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git to /tmp/academic-skills-repo and run:
bash /tmp/academic-skills-repo/install.sh codex protein-drug-design academic-writing
Verify the installed skills in ${CODEX_HOME:-~/.codex}/skills and report the count and any missing core SKILL.md files.
```

### Cursor / Windsurf (`~/.agents/skills` + Rules 指向)
```text
请帮我安装 RuijinHospitalVNAR 的科研插件：
1. 克隆 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git 到 /tmp/academic-skills-repo；
2. 运行 bash /tmp/academic-skills-repo/install.sh cursor protein-drug-design academic-writing（若我在用 Windsurf 请把 cursor 换成 windsurf）；
3. 把脚本输出的 Rules 指向行原文发给我，并询问我是否需要写入当前项目的 .cursorrules / Windsurf Rules。
```

---

## 3. 全生态一键联动 Prompt（同时安装本仓库 + 姐妹仓库 `Scientific-Figure-Skills`）

```text
请帮我一次性安装 RuijinHospitalVNAR 全套科研技能生态（蛋白设计 + 学术写作与国自然基金 + 科研绘图与 PPT）：
1. 克隆 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git 到 ~/.local/src/academic-skills-plugins，
   运行 bash ~/.local/src/academic-skills-plugins/install.sh <自动识别你的agent目标> protein-drug-design academic-writing
2. 克隆 https://github.com/RuijinHospitalVNAR/Scientific-Figure-Skills.git 到 ~/.local/src/scientific-figure-skills，
   将其 skills/ 下的技能同样安装到上述目标目录（或运行其 install.sh）。
3. 汇总两个仓库分别安装的技能清单与总数，并提醒我重启会话生效。
```

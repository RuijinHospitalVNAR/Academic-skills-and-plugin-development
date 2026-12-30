# Agent Skills & MCP Development Toolkit (`skill-dev-plugin`)

面向 Agent Skills 与 MCP 开发者的全生命周期治理工具箱（**4 项技能** + 脚手架模板），实现 **生态发现 → 模板创建与查重台账 → 质量评审** 闭环。

## 技能清单（4 项）

| 技能 | 定位 |
|---|---|
| `find-science-skills` | 科研 Skill 与 MCP 生态目录检索与筛选 |
| `skill-manager` | 技能生命周期管理：查重对比、吸收/合并/下架决策、台账与只追加审计日志 |
| `skill-criticagent` | Agent Skill（`SKILL.md`）结构、触发边界与实用性评审 |
| `mcp-criticagent` | MCP Server 与工具设计质量评审 |

配套技能模板见 [`templates/skill-template/`](templates/skill-template/)。

## 快速安装

```bash
bash ../install.sh claude skill-dev
# 或在本目录直接运行
bash install.sh claude
```

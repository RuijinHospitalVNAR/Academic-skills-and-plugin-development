# Academic Writing, Peer Review & Grant Plugin (`academic-writing-plugin`)

面向科研论文与基金申报全周期的写作技能插件（**18 项技能**），覆盖 **文献精读与卡片 → 论文组织与撰写 → 润色与去 AI 味 → 统计/数据合规 → 引文核查与投稿体检 → 模拟审稿与学位论文审计 → 审稿意见回复 → 国自然（NSFC）基金辅导/诊断/模拟函评 → 专利转化**。

## 技能清单（18 项）

| 阶段 | 技能 | 核心能力 |
|---|---|---|
| **总编排** | `writing-workflow` | 论文发表线 / 国自然基金线 / 专利线路由与阶段质量门禁 |
| **共享底座** | `nature-shared` | 内部统一规范（术语台账、主文本纪律、一致性扫描、期刊格式） |
| **精读素材** | `nature-reader`、`nature-paper-card` | 中英对照精读、单篇论文结构化 PaperCard |
| **组织撰写** | `nature-writing`、`nature-statistics`、`nature-data` | 顶刊论证结构与分节撰写（含 Cover Letter 模板）、统计报告口径审计、Data/Code Availability 声明 |
| **润色去AI味** | `nature-polishing`、`scientific-humanization` | 英文学术润色紧缩、中文科研文本去 AI 味 |
| **核查审稿** | `papercheck`、`nature-ref-verifier`、`nature-citation`、`nature-reviewer`、`thesis-audit-reviewer` | 免密钥投稿前体检、引文真伪核验、CNS 佐证检索、模拟顶刊审稿（含五视角评审模板）、学位论文专项审计 |
| **意见回复** | `nature-response` | Point-by-Point Rebuttal 与逐条改动定位矩阵（含 R→A→C 模板） |
| **基金与转化** | **`nsfc-grant-writer`**、`nature-proposal-writer`、`nature-paper-to-patent` | **国自然（NSFC）2026 新提纲辅导/双轨诊断/五关模拟函评**；通用开题与 NIH/NSF 计划；论文转专利交底书 |

## 快速安装

```bash
# 从仓库根目录安装（推荐）
bash ../install.sh claude academic-writing
# 或在本目录直接运行
bash install.sh claude     # 支持 claude / trae / antigravity / codex / cursor / windsurf / opencode / generic
```

零命令 AI 安装提示词请见顶层 [`AGENT_INSTALL.md`](../AGENT_INSTALL.md)。

## 跨插件衔接
- 靶点调研、结构预测、MD 模拟与验证性统计：[`../protein-drug-design-plugin/`](../protein-drug-design-plugin/)
- 出版级数据图、机制图、多面板组图与学术 PPT：姐妹仓库 [RuijinHospitalVNAR/Scientific-Figure-Skills](https://github.com/RuijinHospitalVNAR/Scientific-Figure-Skills)

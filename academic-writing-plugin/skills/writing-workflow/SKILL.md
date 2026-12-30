---
name: writing-workflow
description: 学术写作、论文发表与基金申报全链路编排器。Use when 用户需要统筹一整篇论文或基金本子的完整流程（如"从文献卡片到成稿润色再到模拟审稿"、"帮我规划这篇 Nature 投稿前的写作、核查与回复流程"、"统筹国自然本子的选题、撰写与函评自查"），或不确定该调用 academic-writing-plugin 中哪一个写作/润色/审稿/核查/基金技能时。自身只做路由、阶段检查点与交接，不替代具体执行技能。
license: MIT
---

# 学术写作与基金申报工作流编排 (Writing Workflow)

本技能是 `academic-writing-plugin` 的路由与编排入口，将用户的文章撰写、投稿审核、审稿回复与基金申报需求映射到最合适的执行技能，并把控阶段间的质量门禁。

## 1. 三条核心流水线

### 线 A：科研论文发表闭环（组织 → 撰写 → 润色 → 核查 → 审稿 → 回复）
```text
[1] 精读与素材沉淀   nature-reader / nature-paper-card
        │ 产出：中英对照精读稿 + 结构化 PaperCard + 术语台账 (nature-shared)
        v
[2] 大纲与分节撰写   nature-writing (+ nature-data 数据/代码声明)
        │ 产出：Claim-Evidence 映射表 + IMRaD 正文草稿 + Cover Letter
        v
[3] 表达润色与去AI味  nature-polishing (英文) / scientific-humanization (中文)
        │ 产出：逻辑紧凑、自然严谨的学术正文
        v
[4] 合规与事实核查   nature-statistics + nature-ref-verifier / nature-citation + papercheck
        │ 产出：统计口径审计 + 引文逐条验真 + 投稿前全面体检报告
        v
[5] 模拟同行评审     nature-reviewer (期刊论文) / thesis-audit-reviewer (学位论文)
        │ 产出：多视角审稿意见与 P0/P1 修订清单
        v
[6] 审稿意见回复     nature-response
          产出：Point-by-Point Rebuttal + 逐条改动定位矩阵
```

### 线 B：国自然（NSFC）与基金申报闭环
```text
[1] 选题锚定与提纲   nsfc-grant-writer (design) / nature-proposal-writer (开题/NIH·NSF)
        │ 产出：六要素跨节一致性矩阵 + 选口/代码建议
        v
[2] 分节辅导起草     nsfc-grant-writer (draft)
        │ 产出：符合当年官方固定提纲的正文草稿
        v
[3] 去AI味与引文核验  scientific-humanization + nature-ref-verifier
        │ 产出：无模板腔正文 + 100% 真实可查参考文献
        v
[4] 双轨诊断与模拟函评 nsfc-grant-writer (audit → review)
          产出：形式审查/逻辑双轨报告 + 五关模拟函评 (A/B/C 评级)
```

### 线 C：成果转化衍生
- 论文/实验材料转专利交底书：`nature-paper-to-patent`。

## 2. 快速路由表

| 用户意图 | 路由技能 |
|---|---|
| 精读单篇论文、做中英对照或论文卡片 | `nature-reader` / `nature-paper-card` |
| 搭论文大纲、写/重构章节、写 Cover Letter | `nature-writing` |
| 英文润色紧缩 / 中文去 AI 味 | `nature-polishing` / `scientific-humanization` |
| 审稿件统计报告规范 / 数据与代码可用性声明 | `nature-statistics` / `nature-data` |
| 查文献引用真伪 / CNS 支撑文献 / 投稿前体检 | `nature-ref-verifier` / `nature-citation` / `papercheck` |
| 模拟期刊审稿 / 学位论文审查 | `nature-reviewer` / `thesis-audit-reviewer` |
| 写审稿意见回复信（Rebuttal） | `nature-response` |
| 国自然（NSFC）本子辅导、诊断、模拟函评 | `nsfc-grant-writer` |
| 开题报告、通用研究计划、NIH/NSF 基金 | `nature-proposal-writer` |
| 论文转专利交底书 | `nature-paper-to-patent` |

## 3. 跨技能门禁与跨插件边界

- **先内容后语言**：先过逻辑/审稿/统计口径，再做润色与去 AI 味，避免白改句子。
- **零编造铁律**：所有引文、统计值、预实验数据必须有源可查；未核实一律标 `[待核实]`。
- **共享规范底座**：所有 `nature-*` 技能共用 `nature-shared` 的术语台账与一致性规范。
- **跨插件转交**：
  - 靶点调研、结构预测、MD 模拟、实验设计与统计计算 → `protein-drug-design-plugin`
  - 出版级数据图、机制示意图、多面板组图与学术 PPT → 姐妹仓库 `Scientific-Figure-Skills`

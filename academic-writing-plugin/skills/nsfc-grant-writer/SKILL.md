---
name: nsfc-grant-writer
description: 国家自然科学基金（NSFC / 国自然）申请书全周期辅导、初稿双轨诊断与模拟函评自查技能。适用于面上项目、青年科学基金（青C）、重点项目及高层次人才项目（青A/青B/海优）的选题凝练、2026 官方提纲起草、跨节逻辑一致性校验、形式审查与写作逻辑风险诊断、五关模拟函评（A/B/C 分级）及人才答辩材料梳理。Use when 用户提到国自然、NSFC、基金本子、立项依据、关键科学问题、申请代码、青基/面上/优青/杰青、本子诊断、模拟函评。边界：通用英文研究计划/开题/NIH·NSF 用 nature-proposal-writer；论文写作与审稿用 nature-writing / nature-reviewer；参考文献真伪核验交 nature-ref-verifier；中文去 AI 味交 scientific-humanization。
license: MIT
---

# NSFC 国自然基金申请书辅导与函评自查

> 定位：面向国家自然科学基金（NSFC）全周期的**结构化辅导、诊断与模拟函评**技能，严格遵守 2026 年"瘦身提质"提纲结构与 AI 使用合规规范。
> 方法论综合参考社区公开经验（`njzjz/nsfc-agent-skills`、`jinyh/nsfc-review`、`jiankang1991/nsfc-benzi-audit`）并针对生物医学、生命科学（C/H 口）及 AI+蛋白设计交叉科学（T 口）场景去芜存菁重构。

## 0. 铁律与红线（不可违背）

1. **绝不修改官方提纲标题**：官方模板的一级、二级标题（如 2026 面上/青C 的“（一）立项依据、（二）研究内容、（三）研究基础、（四）其他需要说明的情况”）一字不可改、一项不可删；仅可在固定标题下使用三级标题组织内容。
2. **严禁事实编造与伪造文献**：不编造预实验数据、样本量、统计显著性或参考文献；文献未检索核实前必须标记 `[待核实]`，最终交 `nature-ref-verifier` 逐条验真。
3. **2026 AI 使用合规底线**：AI 仅用于动态跟踪、逻辑架构梳理、语言打磨与模拟函评诊断；**不得直接代写整本申请书**，所有 AI 辅助生成或整理的内容必须由申请人人工核实并在提交时按基金委要求如实声明。
4. **区隔两类风险**：诊断时严格区分 **“官方形式审查/政策规则风险”**（限项、提纲篡改、代表作贡献缺失、伦理/生物安全、AI 声明——均以当年 NSFC 官方指南为准）与 **“写作逻辑/科学论证风险”**（伪问题、假设-内容-方案断层、创新点空泛）。
5. **以评审人 20 分钟视角反推**：正文原则上不超过 30 页（建议 18–22 页精炼呈现），确保“题目 + 400 字摘要 + 立项依据 + 一张总技术路线图”即可让大同行快速抓到核心价值。

## 1. 四种工作模式（按用户输入自动分派）

| 模式 | 触发场景 | 核心动作与按需加载参考 |
|---|---|---|
| **`design`（选题与逻辑锚定）** | 有初步想法/预实验，要定题、选口（C/H/T 代码）、凝练科学问题 | 确定项目类型（青C / 面上自由探索 vs 目标导向 / 重点 / 人才类）→ 建立 **六要素跨节一致性矩阵**（见 §2）→ 加载 [`references/nsfc-2026-policy-and-outline.md`](references/nsfc-2026-policy-and-outline.md) |
| **`draft`（分节辅导起草）** | 逐节撰写或重写题目、摘要、立项依据、研究内容、方案、基础或人才成果 | 按官方固定提纲逐节辅导，强制检查与一致性矩阵的映射 → 加载 [`references/section-writing-guide.md`](references/section-writing-guide.md) |
| **`audit`（初稿双轨诊断）** | 已有本子初稿（DOCX/PDF/MD），要求找硬伤、改逻辑、查形式风险 | 不替用户篡改事实；先判官方形式审查风险，再查跨节一致性与论证漏洞，区分 OCR/提取误差 → 加载 [`references/peer-review-and-audit.md`](references/peer-review-and-audit.md) |
| **`review`（五关模拟函评）** | 提交前模拟 5–7 位函评专家挑刺与评级 | 按五关递进框架（真问题 → 交叉/机制内核 → 方法站得住 → 验证可信 → 创新与独立性）逐关输出 A/B/C 评级、致命缺陷与可落地修改清单 → 加载 [`references/peer-review-and-audit.md`](references/peer-review-and-audit.md) |

## 2. 核心工具：六要素跨节一致性矩阵（写前必建、审前必核）

起草或诊断任何本子前，先建立/反推出下表；**任一列无法对齐即视为 P0 逻辑断层**：

| 科学假设 / 核心科学问题 | 对应研究目标 | 对应研究内容（3–4 项） | 核心技术方案与关键指标 | 已有预实验基础 / 可行性支撑 | 预期可验证产出 |
|---|---|---|---|---|---|
| 问题 1（机制/规律，非工程目标） | 目标 1 | 内容 1 | 方法 + 对照 + 判定阈值 | 已有数据 / 平台 / 代表作 | 明确可检验结论 |
| 问题 2 | 目标 2 | 内容 2–3 | 方法 + 备选方案（Plan B） | 已有预实验 / 合作基础 | 论文 / 专利 / 候选分子 |

## 3. 项目类型快速分轨

- **青年科学基金（青C，3 年 ~30 万）**：评价核心是**创新潜力与聚焦度**。遵循“1 个研究重点、2 个关键科学问题、3 项研究内容”，切忌铺大摊子；5 篇代表作紧扣选题、优先一作并写清个人贡献。
- **面上项目（4 年 ~50–60 万）**：区分**自由探索类**（重原始创新与前沿价值）与**目标导向类**（重临床/产业痛点背后的基础科学问题）；注重系统性、预实验说服力与风险预案（Plan B）。
- **重点 / 重大研究计划 / 联合基金**：紧扣指南方向，突出“为什么非此不可”的协同优势与里程碑考核指标；注意 2026 重点项目牵头+承担合计限一项。
- **高层次人才项目（青A / 青B / 海优）**：核心不是“堆论文”，而是用一张逻辑总图串联 2–3 项代表性工作的**系统性学术贡献与国际同行客观举证**；拟开展工作遵循“继承、创新、提升、凝练”，答辩 PPT 遵守脱敏与限时规范（详见 [`references/section-writing-guide.md`](references/section-writing-guide.md) §5）。

## 4. 与插件内其他技能的联动

- 润色与去 AI 味：中文正文定稿后交 `scientific-humanization` 清除模板化 AI 腔（保留专业术语与严谨动宾结构）。
- 参考文献核查：立项依据的 ~30 篇核心文献（近 5 年为主 + 权威期刊 + 自身前期工作）交 `nature-ref-verifier` 与 `nature-citation` 验真。
- 配图与技术路线图：概念机制图、技术路线总图、预实验多面板组图转交姐妹仓库 `Scientific-Figure-Skills`（`draw-nature-figures`）。
- 通用英文/国际基金（NIH Specific Aims / NSF / 开题报告）：转交 `nature-proposal-writer`。

## 5. 自动化形式自查脚本与示例

本技能自带零依赖形式与文风预检脚本 [`scripts/nsfc_audit.py`](scripts/nsfc_audit.py)（**直接支持 `.docx` Word 官方模板原稿、`.md` 与 `.txt`**，检查 2026 官方固定提纲标题、400 字摘要上限、30 页篇幅估算、未核实占位符、夸大禁词与口语化表达）：

```bash
python3 scripts/nsfc_audit.py <draft.docx|draft.md> --grant-type youth-c   # 或 general / talent / major
python3 scripts/nsfc_audit.py examples/biomed-vhh-example.md --grant-type youth-c --json
```

脱敏示范本子见 [`examples/biomed-vhh-example.md`](examples/biomed-vhh-example.md)。

## 6. 按需加载参考文档

| 文档 | 内容与加载时机 |
|---|---|
| [`references/nsfc-2026-policy-and-outline.md`](references/nsfc-2026-policy-and-outline.md) | 2026“瘦身提质”官方提纲、限项要点、AI 使用合规红线、生命科学/医学/交叉口选码策略 |
| [`references/section-writing-guide.md`](references/section-writing-guide.md) | 题目、400 字摘要（通用/医学模板）、立项依据、科学问题凝练、方案可行性、人才项目与答辩要点、禁词与文风 |
| [`references/peer-review-and-audit.md`](references/peer-review-and-audit.md) | 初稿双轨诊断清单（形式审查 vs 写作逻辑）与五关模拟函评协议（A/B/C 评级与六段式输出模板） |

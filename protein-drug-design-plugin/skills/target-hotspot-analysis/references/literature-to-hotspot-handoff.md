# 文献调研 → 靶点热点分析数据交接规范

本规范连接上游文献情报技能（`sci-employee-deep-research`、`nature-academic-search`、`nature-downloader`）与下游 [`target-hotspot-analysis`](../SKILL.md)，避免人工二次抄录、编号错位、来源丢失及不同药理终点混用。

**核心边界：调研草案不是 `hotspots.py` 的直接运行输入。** 草案负责保留完整来源与研究语境；运行输入必须满足 [`io.md`](io.md) 和脚本的严格 Schema。二者按本规范映射并复核后再运行，不得仅改文件名后执行。

## 1. 调研阶段交接包

当调研涉及靶点的结合、激动／拮抗、突变活性、亚型选择性或通路偏向时，除研究报告外，应输出：

| 文件 | 作用 | 必需内容 |
|---|---|---|
| `target_brief.yaml` | 冻结比较问题 | 靶标、物种、UniProt、构建体、目标支架、预期功能、目标亚型、反靶、检测体系及待回答问题 |
| `source_registry.tsv` | 登记原始来源 | `source_id`、`doi`、`version`、`fulltext_status`、`retrieved_at`、`figure_or_table`、`notes` |
| `structure_panel.draft.json` | 保存富元数据结构面板 | 结构身份、配体、功能、状态、转导蛋白、实验／预测来源、链、编号映射、分辨率和出处 |
| `mutations.draft.tsv` | 保存配对突变与药理数据 | 参考位点、WT／突变体、配体、检测、原始数值、表达、出处及备注 |
| `numbering_map.tsv` | 固定参考编号到作者编号的映射 | 靶标、构建体、结构、参考位点、作者链、作者残基号、观察氨基酸、映射状态和依据 |
| `evidence_gaps.md` | 保留未决与缺失 | 未获得的结构、结合／表达对照、反靶面板、通路对照、矛盾结果及其对结论的限制 |

研究报告不能替代上述结构化文件。只有摘要或二手综述支持的数据应标为待全文核验，不得伪装成已复核的原始实验读数。

## 2. 调研草案的最低要求

### 2.1 结构与药理面板

`structure_panel.draft.json` 每条结构至少保留：

- `target`、`uniprot_id`、`species`、`construct_id`；
- `pdb_id`、唯一分析 `id`、坐标 `file`；
- `ligand_name`、`ligand_family`、`function_class`、`state`、`transducer`；
- `source`（`experiment` 或 `prediction`）、受体 `chain`、配体 `partner`；
- `resolution`、`doi`、`figure_or_table`；
- 参考编号到作者编号的 `map`，以及工程替换、融合蛋白和缺失区域说明。

候选位点取文献界面、突变位点和各类界面邻域的并集，不能只保留已知阳性位点。空载结构必须独立标为 `apo`，不得填成零接触；未释放坐标时记录文献列出状态，不以预测结构冒充实验结构。

### 2.2 突变与药理表

草案推荐列（Tab 分隔，UTF-8）：

```tsv
target	position	wt_aa	mut_aa	assay_type	ligand	wt_pEC50	mut_pEC50	surface_expr_pct_wt	span_pct	affinity_fold_change	source_doi	figure_or_table	notes
```

核心防错原则：

1. `position` 统一映射到 UniProt 参考序列编号；`wt_aa` 必须与该参考序列一致。工程替换、插入码和融合蛋白偏移写入 `numbering_map.tsv`，不能只写在自由文本备注中。
2. `wt_pEC50` 与 `mut_pEC50` 保留同来源、同靶、同检测、同配体的原始读数。只有 fold change 而没有可比的原始 pEC50 时，不反推伪精确 pEC50。
3. 未测表面表达时留空或按原文标为 `ND`，不得填 `100`。低表达必须保留，因为它可能改变功能解释。
4. `span_pct` 只在原文明确报告该指标时填写；通用 `emax_pct_wt` 与 MC4R 示例中的 `span` 不是可自动互换的同义字段。
5. 直接结合或竞争结果单独保存；`affinity_fold_change` 不得写入 `mut_pEC50`，也不能替代功能读数。
6. 每条记录必须带 `source_doi` 和 `figure_or_table`。无出处、无法定位原文或编号映射矛盾的数据不得进入定量比较。

## 3. 草案到运行输入的字段映射

### 3.1 `panel.json`

运行 Schema 的完整定义见 [`io.md`](io.md) 和 [`../examples/mc4r/panel.json`](../examples/mc4r/panel.json)。核心映射如下：

| 调研草案字段 | 运行字段 | 转换规则 |
|---|---|---|
| 顶层候选位点集合 | `sites` | 以参考氨基酸单字母加正整数表示；同一位点只出现一次 |
| 分析设置 | `cutoffs_A` | 使用递增正数；多阈值用于敏感性分析，不由文献自动决定 |
| `pdb_id` | `entry` | 可选的结构身份核验字段；不能代替唯一分析 `id` |
| 唯一分析 `id` | `id` | 必须非空且不重复；同一条目或重复坐标不得冒充独立重复 |
| `target` | `target` | 使用统一目标标识；跨亚型不直接合并频数 |
| `ligand_name` | `ligand` | 保留原文配体身份和构建形式 |
| `ligand_family` | `series` | 同系列结构共用；用于识别非独立重复和去系列敏感性 |
| `function_class` | `action` | 使用实测功能；未知填 `unknown`，空载独立标为 `apo` |
| `state` | `state` | 记录结构状态；不能仅由结构推断实测功能 |
| `transducer` | `effector` | 如 `Gs`、`Gq`、`none`；无转导蛋白不得写成未测功能 |
| `source` | `source` | 只允许 `experiment` 或 `prediction`；预测绝不改标为实验 |
| `file`、`chain`、`partner`、`map` | 同名字段 | 坐标计算前逐条核验链身份、配体身份、序列方向和作者编号 |
| `resolution`、`doi`、`figure_or_table` | 不进入计算 | 保留在 `source_registry.tsv` 与来源映射中，不得丢弃 |
| `uniprot_id`、构建体信息 | 不直接进入逐结构计算 | 用于身份与编号核验，并记录在交接包中 |

可选 `pairs` 与 `overlays` 只有在研究问题、稳定拟合片段和作者编号映射均明确时才生成；跨结构叠合结果不回填为实验接触。

### 3.2 `mutations.tsv`

`hotspots.py` 当前要求以下**精确表头及顺序**：

```tsv
source	target	assay	ligand	variant	wt_pEC50	mut_pEC50	expression_pct	span_pct
```

字段映射：

| 调研草案字段 | 运行字段 | 转换规则 |
|---|---|---|
| `source_doi`＋`figure_or_table` | `source` | 合并为可追溯定位，如 `DOI#S4`；原文定位同时保留在来源登记表 |
| `target` | `target` | 必须与结构面板中的目标标识匹配 |
| `assay_type` | `assay` | 不同批次、构建体或检测条件使用不同 assay，不跨体系共用 WT |
| `ligand` | `ligand` | 与对应结构及功能比较中的配体名称一致 |
| `wt_aa`＋`position`＋`mut_aa` | `variant` | 核验参考氨基酸后生成，如 `E100A`；`position` 使用纯数字，组合突变用 `/` 分隔且各位点的 WT／突变氨基酸数量必须一致 |
| `wt_pEC50` | `wt_pEC50` | 必须为同一 assay 内一致的有限数值；缺失时不进入 EC50 比值计算 |
| `mut_pEC50` | `mut_pEC50` | 保留数值或原文定义的 `ND`、`NR`、`NA`；不得把无响应当作 0 |
| `surface_expr_pct_wt` | `expression_pct` | 保留原始注释和误差，如 `98±8`；未测不得填 100 |
| 原文明确报告的 `span_pct` | `span_pct` | 原样保留；通用 Emax 不自动转换，未报告则留空 |
| `affinity_fold_change`、`notes` | 不进入 EC50 计算 | 分别保留在结合证据表和交接备注中，供人工判读 |

脚本计算的 `EC50_mut_over_wt = 10^(wt_pEC50 − mut_pEC50)` 只是点估计比，不自动推断显著性、亲和力变化、功能方向或因果机制。

## 4. 编号映射与来源核验

`numbering_map.tsv` 是可选输入；一旦提供给编译器，必须使用以下**精确表头及顺序**：

```tsv
target	uniprot_id	species	construct_id	structure_id	reference_site	reference_aa	author_chain	author_residue_id	observed_aa	mapping_status	evidence	notes
```

- 每行对应一个“结构 × 位点”，必须完整覆盖面板中的全部组合，不得重复或静默补全；`structure_id` 必须存在，`reference_site` 必须属于运行面板；
- `target` 必须与对应结构一致；同一结构在各行的 `uniprot_id`、`species`、`construct_id` 必须自洽，且与结构面板草案中提供的身份字段一致；`reference_aa` 必须与 `reference_site` 的参考氨基酸一致；`author_chain` 必须与面板链一致，面板缺链时无法通过核验；
- `author_residue_id` 使用字符串，允许负号和单字母插入码，并与面板 `map` 中的作者编号完全一致；未显式配置映射时，编译器只按面板既有规则使用参考残基号；
- `mapping_status` 只允许 `verified`、`substituted`、`missing`、`unresolved`。`verified` 要求 `observed_aa == reference_aa`；`substituted` 要求观察氨基酸为不同的标准氨基酸，替换位点不得伪装成 WT；`missing` 要求 `observed_aa` 留空；`unresolved` 默认阻断编译（需先补齐核验，或显式加 `--allow-unresolved-numbering` 并将审计状态标为 `compiled_with_unresolved`）；
- 身份字段和 `evidence` 不得为空，`notes` 可空。编号、链、身份、氨基酸、状态、别名冲突或覆盖范围冲突均直接拒绝，不能靠自由文本备注绕过；
- 提供 `--source-registry` 时，每条来源必须含非空 `source_id` 与 `doi`，且结构面板与突变草案中引用的非空 DOI 必须均已在该登记表中出现；规范化副本随 `provenance_map.tsv` 一并写入输出目录；
- 同源蛋白先做序列／结构对齐，再连接等价位点；禁止仅凭相同序号比较不同亚型。

编译成功后生成规范化的 `numbering_validation.tsv`；`compile_audit.json` 记录原编号表哈希、总行数及四种状态的数量。该文件只证明交叉检查通过，不代替原文或坐标中的人工生物学核验。

## 5. 运行、审定与向下游交接

富元数据草案先经编译器转换和校验：

```bash
python3 skills/target-hotspot-analysis/scripts/compile_hotspot_inputs.py \
  --panel-draft structure_panel.draft.json \
  --mutations-draft mutations.draft.tsv \
  --source-registry source_registry.tsv \
  --numbering-map numbering_map.tsv \
  --out compiled_hotspot_inputs
```

编译器输出严格的 `panel.json`、可选的 `mutations.tsv`、`source_registry.tsv` 和 `numbering_validation.tsv`，以及 `provenance_map.tsv` 和 `compile_audit.json`。来源、分辨率、原始位点字段、亲和力及备注保留在来源映射中；输入哈希、输出哈希和记录数写入编译审计。已经符合运行 Schema 的 MC4R 风格文件也可作为编译器输入，用于兼容性检查和规范化；未提供 `--numbering-map` 时保持原有行为，不生成编号核验结果。

编译及人工复核完成后，执行描述性热点分析：

```bash
python3 skills/target-hotspot-analysis/scripts/hotspots.py \
  --panel compiled_hotspot_inputs/panel.json \
  --contacts contacts.tsv \
  --mutations compiled_hotspot_inputs/mutations.tsv \
  --out hotspot_out
```

没有突变数据时，编译和热点分析均省略对应参数。有坐标时，按 [`io.md`](io.md) 用 `--coords <目录>` 替换 `--contacts <表格>`，并使用新的输出目录。只有命令成功且本次 `audit.json` 完整时才接收结果。

运行输出仍需人工审定：复制 [`decision-template.tsv`](decision-template.tsv)，按“位点 × 角色 × 配体背景”填写支持、反例、功能对照、建议用途、反证实验和来源。脚本的接触统计不自动分配热点等级或淘汰标签。

人工审定后，使用 [`constraint-handoff.yaml`](constraint-handoff.yaml) 向下游传递约束。该交接保留决策引用、适用支架、配体背景、证据快照、反例和反证实验；默认只作注释或软约束，不因单个距离或接触频数自动生成全局硬门。

## 6. 接收检查清单

- [ ] 靶标、物种、构建体、UniProt 和目标支架明确；
- [ ] 结合、效能／效价、亚型选择性和通路偏向未混为同一结论；
- [ ] 草案字段已转换为运行 Schema，而非仅修改文件名；
- [ ] 所有运行位点都有可复核的编号映射；
- [ ] 实验结构、预测结构、文献接触和坐标复算分开保存；
- [ ] 空载、缺失、侧链不完整和工程替换未被当作零接触或 WT；
- [ ] 突变记录保留配体、assay、WT、表达和原始图表出处；
- [ ] Emax、span、亲和力和 pEC50 未作无依据互换；
- [ ] 使用调研草案时，`compile_audit.json`、来源映射和输入／输出哈希齐全；提供编号表时，`numbering_validation.tsv` 与四种状态计数齐全；
- [ ] 本次热点分析 `audit.json` 与输入、输出哈希齐全；
- [ ] `decisions.tsv` 每行均含支持、反例、适用范围、反证实验和来源；
- [ ] 下游约束可追溯到唯一决策行，未决位点未被静默删除。

完整运行定义与回归示例见 [`io.md`](io.md)、[MC4R 案例](mc4r.md) 和 [`examples/mc4r/`](../examples/mc4r/)。

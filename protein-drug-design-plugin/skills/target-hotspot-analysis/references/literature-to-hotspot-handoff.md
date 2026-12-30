# 文献调研 → 靶点热点分析数据交接规范

本规范打通上游文献情报技能（`sci-employee-deep-research`、`nature-academic-search`、`nature-downloader`）与下游 [`target-hotspot-analysis`](../SKILL.md) 的数据契约，避免人工二次抄录错行或遗漏来源。

## 1. 交接产物（2 个标准文件）

当文献调研聚焦于**某靶点（如 GPCR、细胞因子受体、免疫检查点）的激动/拮抗机制、突变活性或亚型选择性**时，调研结束应直接输出以下两份可直接交给 `target-hotspot-analysis/scripts/hotspots.py` 的草案文件：

### (A) `panel.json`（结构与药理分组面板草案）
- 必需字段：`target`、`uniprot_id`、`structures[]`（每条含 `pdb_id`、`ligand_name`、`ligand_family`、`function_class` (`agonist`/`antagonist`/`apo`)、`state` (`active`/`inactive`)、`transducer`、`resolution`、`doi`）。
- 原则：**空载结构（`apo`）必须独立标注，绝不填成零接触**；未查到实验结构时写明 `status: "missing"`，不以预测模型冒充实验结构。

### (B) `mutations.tsv`（同体系配对突变与药理表草案）
推荐列（Tab 分隔，UTF-8）：
```tsv
position	wt_aa	mut_aa	assay_type	ligand	fold_change_ec50	emax_pct_wt	surface_expr_pct_wt	affinity_fold_change	source_doi	figure_or_table	notes
```
- **核心防错原则**：
  1. `position` 必须统一映射到 **UniProt 参考序列编号**，并在 `notes` 标注原文献是否含工程替换/融合蛋白偏移。
  2. 同一突变若只测了 cAMP/功能未测表面表达（`surface_expr_pct_wt`），填 `ND` 或留空，不得填 `100`。
  3. 每行必须带 `source_doi` 与 `figure_or_table`（如 `Fig. 3b` / `Extended Data Table 2`），无出处的数据不得入表。

## 2. 一键交接验证

将生成的 `panel.json`、`mutations.tsv`（及从坐标或文献整理的 `contacts.tsv`）交由 `target-hotspot-analysis` 执行离线统计：
```bash
python3 skills/target-hotspot-analysis/scripts/hotspots.py \
  --panel panel.json --contacts contacts.tsv --mutations mutations.tsv --out hotspot_out
```
详细字段定义与回归示例参见 [`references/io.md`](io.md) 与 [`examples/mc4r/`](../examples/mc4r/)。

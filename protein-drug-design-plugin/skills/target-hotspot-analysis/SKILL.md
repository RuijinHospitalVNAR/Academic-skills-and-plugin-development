---
name: target-hotspot-analysis
description: 当用户要研究靶点热点残基、设计表位、比较激动剂与拮抗剂、分析突变活性、受体亚型选择性或为功能性抗体及配体确定正负约束时使用。Use for target-side hotspot mapping, receptor state comparisons, mutational evidence, agonist versus antagonist discrimination and subtype selectivity.
---

# 靶点热点与功能选择性分析

EN: Evaluate target-side evidence before proposing a design constraint. Keep binding, efficacy, subtype discrimination and signaling bias separate.

## 入口和边界

输入为目标、用途、配体或支架类别、期望功能、对照和可用数据。只给靶点时，先查序列、结构和原始文献，列出暂缺的实验对照，不凭空生成热点。支持 GPCR、其他受体及可溶蛋白。非 GPCR 按项目改用竞争、催化或构象转变等终点。

- 只做同源比对与编号交给 `seq-struct-analysis`，单模型置信度与表位评估交给 `structure-prediction-analysis`。本技能回答“哪些靶点残基值得约束，能支持哪一种结论”。
- 配体侧突变和抗体亲和力成熟交给 `affinity-maturation`。后续批量预测交给 `protein-design-workflow`。本步骤不改引擎、seed、阈值、场景文件、缓存或晋级标签。

## 按证据顺序执行

1. **明确比较问题。** 分开列出结合、效能/效价、亚型差异、通路偏向。靶点内比较同靶不同药理方向，跨靶比较同一配体不同亚型。记录物种、构建体、读数、参照配体、时间和浓度上限。给出来源 DOI、图表位置及 PDB 编号。
2. **建面板。** 以实验结构为主，按配体家族、功能、状态、转导蛋白分层。加入反例和可用的空载结构。空载只用于构象参照，不填成零接触。预测、文献列出的界面和坐标计算独立保存。仅有一种功能组时，明确不能判别方向。
3. **核对编号。** 确认 UniProt 参考残基、物种、作者链、插入码、缺环、融合蛋白及工程替换。提供 `numbering_map.tsv` 时，由 `scripts/compile_hotspot_inputs.py --numbering-map` 交叉检查参考氨基酸、目标、作者链和残基号、替换状态及全部“结构 × 位点”覆盖；冲突或缺行直接拒绝，结果写入 `numbering_validation.tsv`。先将候选位点取为文献、突变、各类界面邻域的并集。无先验时用参考序列的可及区域或逐位扫描，先报告覆盖率。通用编号只作辅助，禁止按同一序号直接比较同源蛋白。
4. **定量结构。** 上游文献调研按 [数据交接规范](references/literature-to-hotspot-handoff.md) 生成结构化草案，先用 `scripts/compile_hotspot_inputs.py` 转成严格运行输入，再按 [数据规范](references/io.md) 跑脚本，保留最近原子对和连续距离。比较多阈值、分层分母、同系列重复与结构缺失。每类至少挑一个反例检查侧链朝向。对齐稳定骨架后分别报告受体内距离、受体单点位移和跨结构刚性叠合。需要主张碰撞时核对元素、替代构象及至少另一套模板。
5. **回查功能。** 按 [证据判读与交付](references/evidence.md) 逐项追溯效价、效能、亲和力、表面表达及通路。优先找结合保留而功能改变的实验。逐个解释正反结果、作者解释与重算不一致的原因。
6. **提出可证伪约束。** 写出定位、构象相容性、潜在排斥、亚型识别与内部观察位点。可重叠。每条列出支持、反例、适用范围和反证实验。人工审定后用 [约束交接模板](references/constraint-handoff.yaml) 传给下游，保留决策引用和证据快照。只把经同体系正负对照验证且独立复测的规则提交给下游评审；默认只做注释或软约束，不生成全局硬阈值。

## 快速运行

以下均在本技能目录中执行。离线示例只需 Python 3.10+，输出路径必须尚不存在。

```bash
E=examples/mc4r
python scripts/hotspots.py --panel "$E/panel.json" --contacts "$E/contacts.tsv" \
  --mutations "$E/mutations.tsv" --out results-offline
python -m unittest discover -s tests
```

有坐标时用 `--coords <目录>` 替换 `--contacts <表格>`，同时指定新输出目录。参考 [MC4R 案例](references/mc4r.md) 了解输入、局限和已知回归值。新靶点替换全部生物学输入，保留统计规则。

## 交付

输出可追溯的结构面板、接触与缺失明细、分层统计、突变及对照、人工审定的热点证据表、验证计划和一页决策摘要。说明未获得的数据、阈值敏感性和不能支持的结论。使用来源与日期，不泄露用户未公开序列。严禁把模型置信度、距离或未报告接触直接变成激动、拮抗、亲和力或选择性标签。

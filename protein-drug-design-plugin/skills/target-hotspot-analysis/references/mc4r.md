# MC4R 人源案例｜2026-12-16

参考序列 UniProt P32245。只含公开结构派生距离、论文数据及结构编号，不含项目序列。示例是证据分析，未验证 VHH 成功率。新靶点请重建面板。

## 复现

按 panel.json 的 entry 从 [RCSB PDB](https://www.rcsb.org/) 获取各条目的原始 mmCIF，命名为大写编号加 .cif，放到坐标目录。在本技能根目录运行以下命令。

```bash
E=examples/mc4r
python scripts/hotspots.py --panel "$E/panel.json" --coords coordinates \
 --mutations "$E/mutations.tsv" --out measured
```

离线运行见 SKILL.md。快照的原始 SHA-256 与环境见 snapshot.json。数据库修订后按各自版本复算。当前共 13 个条目，39 个审阅位点，507 个结构与位点组合。6 行侧链不完整，3 行 N97L 替换。未收录区域不具备阴性含义。几何复算与文献接触分开；reported.tsv 只摘录预印本补充表 2 的受体位点并集，格内是对应小蛋白的配体残基和距离，单位 Å。

[位点决策示例](../examples/mc4r/decisions.tsv) 包含 16 条按配体背景整理的解释，供研究人员复核。Y268 既参与正构定位，又有 THIQ 互换证据，因此分写两行。该表只作示范，脚本不据此分配淘汰标签。

## 校验与解释

- 4 Å 下 E100、I104、D126、H264、Y268、F284 在 10/10 激动剂结构与 3/3 拮抗剂结构均有接触。六者是定位候选，不能单独预测方向。两条 NVC 共有 N97、E100、I104、D126、S188、L265、Y268、M281。H264 仅 NVC4-3 列出，F284 仅 NVC4-20 列出。不可倒推生成时选了这 8 个位点。
- L133 在 4 Å 下为 8/10 和 3/3。L133M 保留 SHU9119 结合却翻转功能，是特定配体的判别证据。按 TM1–4 的 56–67、85–96、132–143、168–179 共 48 个 Cα，将 6W25 分别直接拟合到 7F53、8QJ2，D-Nal 与 L133 最短重原子距离约 2.36、2.23 Å。示意冲突，非实验接触。
- W258 到配体最短距离为 7.56–9.05 和 4.08–4.20 Å。阈值 4→4.5 Å 后拮抗剂由 0/3 变成 3/3，三个最近基团均为 D-Nal。移除该系列后无反例组。将深插入作为人工复核项，不给所有候选规定禁区。
- I129、S188、Y268 的证据来自 THIQ 对 MC1R 等价位点的互换实验。pN162 的 MC4R V103、F184、Q273 属结构候选；其中 F184 与配体 I102 最近约 4.34 Å。受体 V103 与 VHH V103 分开记。NVC 的亚型功能数据不能证明上述接触有因果性。
- 4 种配体共 144 行突变体记录。Zhang 等补表 S4/S8/S9/S11，span 为最大响应与载体基线之差的归一化值。含组合突变和低表达记录，必须结合原文标注阅读。原始显著性标识不由脚本重新计算。

## 原始依据

1. [Zhang et al., Cell Research, 2021](https://doi.org/10.1038/s41422-021-00552-3)，图 2–6，补表 S4、S8、S9、S11。
2. [Heyder et al., Cell Research, 2021](https://doi.org/10.1038/s41422-021-00569-8)，图 5，H264/F261 与 TM6。
3. [Yang et al., JBC, 2002](https://doi.org/10.1074/jbc.M201343200)，L133M 的功能反转。
4. [Fontaine et al., Nature Communications, 2024](https://doi.org/10.1038/s41467-024-50827-7)，图 6 与补图 7–9。
5. [Muratspahić et al., bioRxiv 预印本 v1](https://doi.org/10.64898/2026.12.10.771778)，Methods、图 2–3 与补表 2。数据摘编，原文 CC BY 4.0。
6. [Yu et al., Science, 2020](https://doi.org/10.1126/science.aaz8995) 与 [J Med Chem, 2024](https://doi.org/10.1021/acs.jmedchem.3c01822)，三套非活性态。
7. [Feng et al., APSB, 2026](https://doi.org/10.1016/j.apsb.2026.06.035)，21LT。各坐标的出处见 panel.json 的 entry。

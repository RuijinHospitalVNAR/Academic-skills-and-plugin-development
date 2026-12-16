# 输入、输出与复算

## 最小输入

按 `examples/mc4r/panel.json` 的格式提供 JSON。按一个统一参考编号系建立面板。以下为无生物学含义的格式示例。

```json
{
  "sites": ["A11", "G22"],
  "cutoffs_A": [3.5, 4, 4.5, 5],
  "structures": [
    {"id":"caseA","file":"caseA.cif","target":"target_species","chain":"R",
     "ligand":"binder1","series":"scaffold1","action":"unknown",
     "state":"unknown","effector":"none","source":"prediction",
     "partner":{"chain":"L"},"map":{"A11":"34A","G22":"45"}}
  ],
  "pairs": [["A11","G22"]]
}
```

- `sites` 用参考氨基酸单字母加正整数。每个位点只出现一次。同源蛋白先对齐，再分别以各自 WT 建面板，用对齐列连接结果。跨靶点不直接合并频数。
- `id` 唯一。可选 `entry` 核对结构名。不同条目共享支架时共用 `series`。同一条目、重复坐标或多拷贝不作独立重复。选择一个有依据的代表，其他拷贝作为独立敏感性检查。不得在同一面板内重复编号或文件内容。
- `action` 用实测功能，未知填 unknown。部分激动剂、反向激动剂、拮抗剂分组。不同检测情境分开运行。`state` 记录模型状态，`effector` 填 Gs、Gq、none 等，`source` 只可为 experiment 或 prediction。不能凭结构将预测标为已实测。
- `file` 是坐标目录内文件名。单模型、单受体链和单配体链。采用 author chain 和 author residue ID。`map` 以字符串显式覆盖偏移、负号、插入码，缺省使用参考序号。先确认链的序列和方向。受体必须是标准氨基酸聚合物。
- `partner` 仅设 chain 时选择整条聚合物链，包括聚合物内的非天然氨基酸。小分子用三个键，如 `{"chain":"R","name":"1I8","seqid":"601"}`。多链配体按链分开复算，先在同一生物复合物内逐位取最小值再汇总。离子、水桥另行标注，不能把多条独立链当成同一对象。
- `pairs` 可选，按同一受体两位 Cα 直接测距。有 Cα 且氨基酸一致时即使侧链不全仍可算。缺失输出空值。
- `overlays` 可选，见案例。from 指配体来源，to 指参照受体。fit 为两侧受体作者序号对应的字符串对，至少三个互异、非共线、经结构检查的 Cα。sites 必须在目标结构完整。只变换来源配体，计算其与目标残基的最短距离。输出拟合 RMSD，未经松弛的几何假说单列，不回填接触统计。

## 执行及审计

```bash
python -m pip install 'gemmi>=0.7,<0.8' 'numpy>=1.24'
python scripts/hotspots.py --panel panel.json --coords coordinates --out measured
```

可选 `--mutations mutations.tsv`，见例表。仅比较同来源、同靶、同测定、同配体的 pEC50，单位基准为 mol/L。不同批次或构建体用不同 assay。ND、NR、NA 分别保留为未能拟合、无响应和缺数据；原文定义优先。expression_pct、span_pct 保留原始注释。脚本只算点估计比，不推断显著性。

- `contacts.tsv` 也是离线输入。UTF-8、制表符、原始表头。每个 id × site 一行。status 为 ok、missing、incomplete 或 substituted。后三者留空距离并排除。替换单列时保留 observed。只用正占有率重原子，每残基按平均占有率最高的 altloc，平局按字母序，保留共享原子。对配体仅量取已建模部分，缺失的配体侧链和局部分辨率仍需人工检查。距离按未舍入的数值 ≤ 阈值计算，不能据此判定氢键。
- `summary.tsv` 按目标、来源、功能、状态及耦联分层。`pooled.tsv` 仅合并状态与耦联，单独用于概览。contacts / measured 为有效结构分数，excluded 为排除数，分母 0 表示无可评估结构。series_any / series_measured 表示至少一个成员接触的系列占比，不能视为独立试验。区间及中位数以 Å 给出。
- `effects.tsv` 输出 10^(pEC50_WT − pEC50_mut)。`geometry.tsv` 只在坐标模式并声明 pairs 或 overlays 后生成。`audit.json` 保存输入哈希、输出摘要和排除数。只有命令成功且有本次审计文件才接收。离线重放不验证原始坐标，换文件或编号必须重算。
- 不支持多模型自动取首个、同链内嵌肽段或非蛋白受体。按研究问题另行拆分并登记。若 panel 不完整或映射矛盾，停止该比较并逐项说明，已有独立证据仍可交付。

# 场景：MC4R × VNAR（`mc4r-vnar`）

de novo binder 设计 + Gs 三元效价读数。本目录是该场景**唯一的差异化配置来源**；
通用规则在 `../../SKILL.md` 与 `../../core/`，本文件只讲「这个场景怎么用、为什么这么配」。

## 1. 这个场景做什么

```text
S0 生成（boltzgen / AnewOmni / RFD4 beam search）
  → S0.0 靶点校准（Mol-1：3 对照 + 候选库背景 → 阈值表）
  → S0.5 Mol-1 5s×1 triage（弃置 / 复核 / PASS）
  → S0.8 RFD4 partial diffusion 精修（B2 定稿：S0.5 之后、S1 之前；试点不做）
  → S1 Mol-1 + OD 各 100s×1 双轴（全部协议 s×1：sample 是伪重复，统计单位 = seed）
  → S2 sanity → S3 三元（binder + 受体 + Gα/Gβ/Gγ）→ S4 能量与交接
```

**ipSAE 第二轴在本场景的位置（v0.9.13）**：ipTM 之外的第二条分诊轴，取两轴中较差的标签（任一轴越线即降级）。
门线按「引擎 × 体系」分别标定（`gates.s05.ipsae`），因为没有 PAE 的组合无法计算：

| 阶段 | 引擎 × 体系 | 现状 |
|---|---|---|
| S0.5 复核 / S1 正交 | OpenDDE × 二元 | **已启用**：OD 默认落盘 full_data；门线 0.150 / 0.453（2026-12-10 派生，见下） |
| S0.5 triage / S1 主读 | Mol-1 × 二元 | 只报告：历史批次全部没有 full_data PAE；补跑对照后可定线（步骤见 §2b） |
| S3 三元 | OD / Mol-1 × 三元 | 只报告：pN162 对照表位不同、无同型阴性，暂不设门 |

## 2. 怎么用（命令）

```bash
CORE=../../core
S=.                       # 本目录
export PDD_WORKSPACE_ROOT=/path/to/workspace     # 替换为实际工作区根目录

# 0) 校验配置（schema + 语义；缺占位符/序列长度不符/MSA 记录数不符都会报错）
python3 $CORE/pdd.py validate --scenario $S

# 1) S0.0：生成对照的引擎输入（阳性 1 + 阴性 2；落盘后自动校验顶层类型与 MSA 路径）
python3 $CORE/pdd.py build-controls --scenario $S --out <面板目录> --engine primary --protocol s05

# 2) 跑完引擎后汇总阈值表（对照 + 背景 → s00_thresholds_*.json + 报告）
python3 $CORE/pdd.py calibrate --scenario $S --out <面板目录> \
       --controls-root <面板目录>/primary_out

# 2b) 新候选首轮：1 seed；同序列别名不重复生成作业
python3 $CORE/pdd.py schedule --scenario $S --protocol s05 --candidates <id,sequence.csv> --out <首轮目录>
# 引擎完成后登记（作业名自带输入指纹短标识；改过输入的同名计划登记不上旧结果）
python3 $CORE/pdd.py cache --scenario $S --protocol s05 --engine primary \
       --requests <首轮目录>/requests.jsonl --results '<结果 glob>' --out <缓存目录>
# 已有读数中位数距弃置线≤0.0567或达到复核线时，只补剩余 seed至原协议5个。
# 门值直接读 gates.s05（source=s00，已写回）——不需要 --thresholds；显式传入的表必须 ready 且与正式门一致，
# 临时表（缺对照/分离度未通过）或未接受的派生表会被拒绝，不会触发补种子。
python3 $CORE/pdd.py schedule --scenario $S --protocol s05 --candidates <id,sequence.csv> \
       --cache <缓存目录>/cache.jsonl --out <补种子目录>
# 产出两份清单：requests.jsonl（仅新提交，派单/登记用）+ evaluation.jsonl（已复用 + 新提交，打标/几何用）

# 3) 候选级打标：首轮 + 补跑按「候选 × 输入指纹」归并（seed 为统计单位）；不给 --requests 则按作业名
python3 $CORE/pdd.py label --scenario $S --thresholds <面板目录>/s00_thresholds_MC4R_mol1.json \
       --results '<首轮 glob>' '<补跑 glob>' \
       --requests <首轮目录>/requests.jsonl --requests <补种子目录>/evaluation.jsonl --csv labels.csv
# ⚠️ 补种子轮必须传 evaluation.jsonl：只传 requests.jsonl 会漏掉已复用的历史 seed（目标 5 个 → 只算 4 个）；
#    复用作业的历史结果自动纳入读取，不需要把历史目录加进 --results
# 历史复用只认 evaluation.jsonl 登记过的 result_path：--results 范围里同名同 seed 但未登记的文件计入
#    n_unregistered 并忽略（不会顶替已登记文件）；已登记文件缺失 → PENDING + missing_seeds
# 同一候选改过输入 = 两个输入版本，分别输出并告警（只传一版清单 = 选定该版本）
# 清单即预期 seed 集合：排了 5 个 seed 只回 4 个 → PENDING（补跑未齐，不下结论），missing_seeds 列出缺的 seed；
# PENDING/INCOMPLETE 行的 s1_in_pool / s1_axis2_highconf 为空，不会被当作晋级信号
# 结果归属按引擎/协议/作业名/seed 核对：放错目录的结果不认领（n_misplaced），不会凑成 PASS
# 已排期无结果 / 读数非有限的候选标为 INCOMPLETE；整批无结果 rc=1 且旧 CSV 被表头覆盖
# ⚠️ 全部命中缓存时 schedule 会写出空 requests.jsonl：显式传空清单只报「无计划作业」，不要误当成按作业名扫描
# ⚠️ 多个 --results glob 重叠时同一文件只计一次；不同文件的独立重复测量照常保留
# ipSAE：上面这条 Mol-1 命令不启用第二轴（Mol-1 历史结果没有 PAE、gates.s05.ipsae 里也没有 primary 的线）
#    → labels.csv 的 median_ipsae 留空、标签与以前完全一致；换了带 PAE 的新结果才会自动填上

# 3b) ipSAE 第二轴：OpenDDE 二元结果（--engine orthogonal 时自动启用 gates.s05.ipsae.orthogonal.binary 的线）
#    ⚠️ 正式筛选必须传 --requests <plan>/evaluation.jsonl（v0.9.31 P1）：兼容口径只按发现的文件计数、
#       不知道哪些计划 seed 尚未返回——同一份 1/100 的结果，不传清单会显示 LOW_SEEDS + S1 双轴 True，
#       传清单才是 PENDING + 三列留空。历史结果没有清单时只能当探索性报告（CLI 会打「完整性未核实」）
python3 $CORE/pdd.py label --scenario $S --engine orthogonal --protocol s1 --thresholds <OD 的阈值表> \
       --results '<OD 二元结果 glob>' --requests <plan>/evaluation.jsonl --csv labels_od.csv
# 输出多出 median_ipsae / ipsae_variant / median_ipsae_max / median_ipsae_asym / median_ipsae_min /
#    n_ipsae_seeds / ipsae_missing_seeds；s05 = ipTM 轴与 ipSAE 轴中较差者
# ⚠️ 复核两方向分歧大的候选：看 median_ipsae_min 与 min−max 差值（min 低 = binder 与受体对界面的自信程度不对称）；
#    min 先作复核列、不立门——待流式验证命中率数据（同名额下 max vs min 各自捞到 / 漏掉哪些阳性）再评估
# 启用后没有任何可算读数的 OD 结果判 INCOMPLETE（不静默放行）；可判 seed 占比 < min_seed_coverage（默认 0.6）
#    → 同样 INCOMPLETE 且不给 S1 晋级信号；阈值表不再携带 ipSAE 线（裸线曾跨体系泄漏），线只属于场景 gates
# ⚠️ 阈值表要属于 OD：Mol-1 的表会被 check_thresholds 按表的 engine_key 拒绝（跨引擎门值不可比）
# 2026-12-10 真实 S1 OD 100s 结果（18 候选 × 100 seeds）在本线下的分布：PASS 2（c0062 0.658、c0077 0.518）/ REVIEW 1（c0027）/ DROP 15
#
# 在 Mol-1 上启用 ipSAE：**PAE 政策已生效**（scenario 的 engines.primary.pae_required_min_seeds=5）——
#   本场景全部 Mol-1 协议（s05/s1/s3/s35，seed 数均 ≥5）的运行必须带 --need_atom_confidence true：
#   schedule 会在 requests.jsonl 逐行标注 pae_required 并提示；cache --requests 登记时核验 full_data，
#   缺 PAE 直接拒绝登记（历史结果走 --inputs-glob 只计数告警，无法事后补算）。
#   剩余步骤（需要 GPU 补跑一次）：
#   ① 对照重跑：python3 $CORE/pdd.py build-controls --scenario $S --out <面板目录> --engine primary --protocol s05
#      （会打印 [PAE 必须须开启] 提示）→ 跑引擎时带 --need_atom_confidence true
#   ② 再跑一个背景层（任一 calibration.background.strata 的 inputs_glob，同样带该开关）
#   ③ 只报告读数：python3 $CORE/pdd.py label --scenario $S --engine primary --protocol s05 \
#         --thresholds <面板目录>/s00_thresholds_MC4R_mol1.json --results '<对照 glob>' '<背景 glob>' --csv ipsae_panel.csv
#   ④ 按 S0.0 同一规则定线（弃置 = 设计级 ipSAE 的 P50–P60 中点，复核 = P75–P85 中点；核对阳性 ≥ 背景 P80、阴性 < 弃置线）
#   ⑤ 写入 scenario.yaml 的 gates.s05.ipsae.primary.binary（source=manual，注明日期与分位），之后 Mol-1 打标自动启用第二轴

# 4) 候选池（RFD4 生成结果 → 谱系去重 → Mol-1/OD 输入）
python3 $CORE/pdd.py pool --scenario $S --gen-dir <生成 out_dir> --out <池目录> --protocol s1

# 5) 几何硬门（二元或三元；对照验证用 --role control；四态 PASS/FAIL/PENDING/INCOMPLETE）
python3 $CORE/pdd.py geometry --scenario $S --root <引擎输出根> \
       --engine orthogonal --assembly ternary --role control --all-samples --out <几何目录>
# --all-samples 仅用于「同一 seed 内姿态是否一致」的诊断（历史的 5 seeds × 5 samples 批次）；不是把 sample 当独立样本。
# 结构按完整样本编号匹配：缺本样本 CIF 的样本进入 INCOMPLETE，不拿 sample 0 的结构顶替
# 已启用判据缺读数（如参照结构未给、SASA 不可用、pair 读数缺失）→ INCOMPLETE 并在 missing 列说明
# 给了 --requests 时：已排期但连 summary 都缺的作业合成记录进入 INCOMPLETE，不会从报告里消失；
# 排了多个 seed 但补跑没齐 → PENDING；整批无记录 → rc=1 并用空表覆盖旧报告
# 给了 --protocol 时只认该协议的清单作业（同 seed 的其他协议记录不混入）；放错目录的结果不认领
```

## 3. 配置示例（关键字段，完整见 `scenario.yaml`）

```yaml
id: mc4r-vnar
scaffold: {type: VNAR, numbering: {tool: ANARCII, mode: vnar}, length_range: [95, 130]}
target:
  construct: {sequence_file: sequences/target_construct.fasta, length: 259}
  msa: {path: <WORKSPACE_ROOT>/.../mc4r_unpaired_12289.a3m, n_seqs: 12289, kind: unpaired}
  pocket: {residues: [75, 136, 145], numbering: construct, residues_named: {N123: 75, F184: 136, V193: 145}}
assemblies:
  binary:  {chains: [{id: A, role: binder, source: design}, {id: B, role: target, source: target}]}
  ternary: {chains: [A binder, B target, C/D/E partner(Gα/Gβ/Gγ, sequence_file + record_name)]}
engines:
  primary:    {name: Mol-1,     dialect: mol,     top_level: list, results: {layout: mol1}}
  orthogonal: {name: OpenDDE,   dialect: opendde, top_level: list, results: {layout: opendde}}
  fuse:       {name: AlphaFold3, dialect: alphafold3, top_level: dict, trigger: 双引擎同判 A 但实验阴性}
protocols:
  seed_root: 87231
  s05: {engine: primary, seeds: 5, samples: 1, assembly: binary}
  s1:  {engines: [primary, orthogonal], seeds: 100, samples: 1, assembly: binary}
  s3:  {engine: primary, seeds: 50, samples: 1, assembly: ternary}
scheduling:
  protocols:
    s05: {initial_seeds: 1, near_gate: s05_discard, near_margin: 0.0567,
          near_gate_seeds: 5, promotion_gate: s05_review, promotion_seeds: 5}
calibration:
  controls: [pos_pn162(VHH, same_binding_mode=false), neg_cd3e_c0059, neg_alcam_0011]
  background: {dedup_by: binder_sequence, duplicate_policy: pool_seeds, strata: [keep6e, drop6e, a1_top3, s30_rollout]}
gates:
  s05: {discard: 0.501, review: 0.682, source: s00}
  s1:  {pool_floor: 0.441, axis2_highconf: 0.725, axis2_frac_min: 0.5, ipsae_veto: drop, source: s00}   # ipsae_veto: drop(默认) | review | off
  # ipSAE 第二轴：按「引擎 × 体系」分别标定；没写的组合不启用（只报告）
  s05.ipsae.orthogonal.binary: {discard: 0.150, review: 0.453, source: manual}   # OD 二元；Mol-1 与三元未设线
geometry:
  criteria: {max_pocket_min_dist: 15.0, max_binder_rmsd_vs_ref: 4.0, min_contact_recall: 0.5, interpenetration_cutoff: null}
  ipsae: {report: true, variant: max}   # 每样本 ipSAE 只报告（min_ipsae 未标定；三元不判门）
  reference: {structure: <WORKSPACE_ROOT>/.../REF_8QJ2_experiment.pdb, target_chain: A, binder_chain: D, applies_to: [control]}
generation:
  routes: [boltzgen, anewomni, rfd4-beam(config=vnar_beam_final.yaml, playbook=playbook.md)]
  pool: {strategy: lineage_dedup, final_checkpoint: 2, early_checkpoint: 0, survivors: 3, n_branch: 2, per_lineage: 1}
refinement: {enabled: true, position: after_s05, partial_t: [0.1, 0.2], children_per_parent: [3, 4]}
```

## 4. 本场景的实测结论（都有计算依据）

**验证状态总览**（结构预测支持组装与姿态判断；功能结论由对应实验读数支持）：

| 环节 | 状态 | 依据 / 缺口 |
|---|---|---|
| 二元（binder + 受体）校准 | **已完成** | S0.0：3 对照 + 背景 n=672 → 阈值表已写回 `gates.s05/s1`（source=s00）；分离度 +0.429 通过 |
| ipSAE 第二轴（OpenDDE × 二元） | **已启用**（Mol-1 / 三元只报告） | 2026-12-10：OD 二元背景 n=64 设计 → 弃置 0.150 / 复核 0.453；阳性 0.544、三个阴性 ≤ 0.039；S1 OD 100s 实测 PASS 2 / REVIEW 1 / DROP 15 |
| 三元（+ Gs）几何诊断 | **已做，判不过** | OD 真 pN162，5 seeds × 5 samples（有效 seed n=5）：受体叠合 RMSD 1.32 Å（受体可信），binder CA RMSD 中位 9.56 Å、链间最小重原子距中位 1.50 Å → 取向错误 + 碰撞；接触复现 25/32（recall 0.78）**通过**，不是判据 |
| S3 pair 门 | **待校准** | Mol-1 标度的三元对照面板未重建，`gates.s3.pair_gate` 为空；历史 AF3 标度只作参考 |
| 功能读数验证 | **待实验** | 计算只给组装难易度排序，不是激动检测器；激动/拮抗结论须由 Gs 偶联实验读数支持 |

| 项 | 数值 | 来源 |
|---|---|---|
| S0.0 阈值（pool_seeds 口径） | 弃置 0.501 / 复核 0.682 / 池下限 0.441 / 轴二 0.725；背景 n=672、合并读数 3515 | 核心 `calibrate` 复算 |
| 旧口径阈值（keep_first/stratum） | 0.499 / 0.680 / 0.440 / 0.722；n=687 | 官方脚本重跑，与核心逐值对拍 |
| 对照 | 阳性 pN162 0.8967；阴性 CD3E 0.2085、ALCAM 0.1337；分离度 +0.429 通过 | Mol-1 5 seeds |
| 轴二门 | 背景项 0.725；阳性项 0.797 **不可用**（阳性是 VHH 且结合模式不同 → 不同型） | §7.6 同型铁律 |
| ipSAE 第二轴（OD 二元，口径 max） | 弃置 **0.150（暂定）** / 复核 0.453：背景 P50 0.113 / P60 0.186 / P75 0.386 / P85 0.519（n=64 设计 = RFD4 复核池 46 + S1 100s 池 18，设计级取 seed 中位）；只用 RFD4 池为 0.236 / 0.481 | 官方 ipsae.py；对照 pN162 0.544、ALCAM 0.039、CD3E 0.030、Nb35 0.017（各 5 seeds）；设计级 Spearman(ipTM, ipSAE)=0.977。**v0.9.30 复核**：弃置线对背景池组成敏感（RFD4-only → 合并 −36.4%），且 S1 池 18 设计同时参与定线与效果评价（循环）；复核线稳定（−5.8%）。两条线均**未经实验结合数据验证**；S1 否决策略因此取 `drop`（可配置），实验回验后按需调整 |
| 三元 ipSAE 参考值（只报告，**不是门线**；口径 asym = binder→受体） | pN162 0.662、α-MSH 0.388、setmelanotide 0.351、SHU9119 0.021（配体对照 ipTM 却都在 0.93–0.95）；RFD4 三元 c35 0.735 / c44 0.589 / c34 0.191；早期设计集 19 个三元作业全部 0.000（ipTM 0.59–0.67） | OD 三元：对照 5 seeds、RFD4 各 20 seeds、设计集 99 份；三元无同型阴性 → 不设门 |
| 引擎跨运行不可复现 | 同一序列+受体+MSA+seed 在不同 job 读数不同（例：seed 87231 → 0.3733 / 0.3940 / 0.3689）；运行间 SD 中位 0.0121 | 6e 与 step30_arms 对拍 |
| OD 三元真 pN162（5 seeds × 5 samples，有效 seed n=5） | 受体叠合 RMSD 1.32 Å；**binder CA RMSD 中位 9.56 Å（6.8–10.9）**；接触复现 25/32（recall 0.78，指 32 个实验接触残基中复现 25 个，与样本数无关）；链间最小重原子距中位 1.50 Å（0.71–2.03） | 核心 `geometry` |

### ⚠️ 一处历史口径更正

此前记录的「OD 三元：实验 22 个接触只复现 5–6 个」在当前可复现口径下**无法复现**：
按 5 Å 重原子口径，实验 pN162 接触受体 **32** 个残基、OD 预测复现 **25** 个（recall 0.78）；
任何截断（3.5/4.0/4.5/5.0/6.0 Å）下复现数都 ≥8。
「门控过 ≠ 姿态对」的正确依据是 **binder 取向 RMSD 9.5 Å + 链间严重碰撞**，不是接触复现率。
引用前必须重算。

## 5. 局限与风险

- 阳性对照与设计**不同骨架且不同结合模式** → 轴二门主用背景项。
- 几何门的 `min_contacts` / `min_buried_sasa` / 表位一致性**尚未标定**；`interpenetration` 因 OD 三元
  5 seeds × 5 samples 全部 25 个样本均存在严重碰撞而暂置 null（只报告；sample 为伪重复，有效 seed n=5）。
- S3 pair 门未产出（Mol-1 标度的三元对照面板未重建）。
- 背景来自 beam_v3 候选；定稿流程（方案 A）的候选池分布接近但不相同，首批运行后应复核。
- S0.5 首轮使用 1 seed，近门或晋级候选补至 5 seeds，以降低大规模初筛的初始算力。
  单个案例不能证明 1 seed 与 5 seeds 的效率差异；该策略不声明统计等价，也不自动淘汰。
  0.0567 是本场景 seed-SD 中位数，不是同 seed 跨 job SD 0.0121。
- 嵌合构建体在不同区段相对实验编号的偏移不同（39/48/57）→ 一切编号换算必须走序列比对
  （核心 `geometry.align_pairs` 已如此），不得用单一偏移。

## 6. 待办（见 `scenario.yaml` 的 `extras.pending`）

- `vnar_partial.yaml` 重跑比例 0.4167 → 0.1–0.2
- 候选池 `family` 字段 + 按 S0.5 标签导出 PD 输入（`s05_labels` / `pd_manifest` / `family_table`）
- `vnar_beam_final.yaml` 端到端首跑
- Mol-1 标度三元对照面板重建（产出 S3 pair 门）
- 几何门三项判据标定

## 7. 文件

| 文件 | 用途 |
|---|---|
| `scenario.yaml` | 唯一配置来源 |
| `playbook.md` | RFD4 beam search 实战手册（命令级，MC4R 战役固化） |
| `sequences/target_construct.fasta` | MC4R 构建体 259 aa |
| `sequences/gs_ternary.fasta` | Gα/Gβ/Gγ（189/337/55 aa，取自 7PIU） |

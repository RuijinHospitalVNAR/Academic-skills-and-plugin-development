# 场景：MC4R × VHH（`mc4r-vhh`）

RFD4 首次在 MC4R 上跑 **VHH 骨架**的 de novo 激动剂导向战役。本目录是该场景**唯一的差异化配置来源**；
通用规则在 `../../SKILL.md` 与 `../../core/`。TPP 与全套默认口径于 2026-12-09 由用户定稿，
执行计划见 `<WORKSPACE_ROOT>/VNAR_design/results/MC4R_VHH_RFD4_redesign_plan_v2_261209.md`。

## 1. 这个场景做什么

```text
S0 RFD4 beam search 生成（定稿配置；4 官方框架 × 2 方位，CDR3=13，25 reps/条件）
  → S0.0 VHH 背景校准（Mol-1：4 对照 + 10 月 VHH 面板背景 → 阈值表；P2 后用 RFD4 VHH 池刷新）
  → S0.5 Mol-1 triage（首轮 1 seed，近门/晋级补至 5）
  → S0.8 RFD4 partial diffusion 家族精修（B2 定稿：S0.5 之后、S1 之前；试点不做）
  → S1 Mol-1 + OD 各 100s×1 双轴 + 几何硬门
  → S2 sanity → S3 三元（binder + 受体 + Gs；激动剂 TPP 的主功能读数）→ S4 能量与交接
  → 湿实验（第二轮优先；入组前须过第一轮 cAMP 计算-实验一致性复盘）
```

**与 `mc4r-vnar` 的关系**：同靶点、同受体构建体、同 MSA、同评估协议——唯一变量是骨架。
两条线并行即可回答「VHH vs VNAR 通过率 / 置信度 / 二硫完整性」；10-09 的「VNAR > VHH」
判断产自别的生成器与 AF3 标度，在本场景只作**待检验假设**（P0.2 用现行协议重判 10 月 VHH 面板）。

## 2. 怎么用（命令）

```bash
CORE=../../core
S=.                       # 本目录

# 0) 校验配置（schema + 语义）
python3 $CORE/pdd.py validate --scenario $S

# 1) P0 校准：对照输入（与 mc4r-vnar 校准输入逐字节一致 → 已有读数可 cache 登记复用）
python3 $CORE/pdd.py build-controls --scenario $S --out <面板目录> --engine primary --protocol s05
#    10 月 VHH 面板背景快照：schedule → Mol-1 5s×1 → cache（结果落 background.strata 的 glob）
python3 $CORE/pdd.py calibrate --scenario $S --out <面板目录> --controls-root <面板目录>/primary_out
#    首次因背景异源预期 status=provisional；P2 后加 RFD4 VHH 池层重跑 → --update-gates 写回并同步本文件

# 2) S0.5：首轮 1 seed；近门/晋级补至 5（门值为空时 schedule 报错——这是预期，不算 bug）
python3 $CORE/pdd.py schedule --scenario $S --protocol s05 --candidates <id,sequence.csv> --out <首轮目录>
python3 $CORE/pdd.py cache   --scenario $S --protocol s05 --engine primary \
         --requests <首轮目录>/requests.jsonl --results '<结果 glob>' --out <缓存目录>
python3 $CORE/pdd.py schedule --scenario $S --protocol s05 --candidates <id,sequence.csv> \
         --cache <缓存目录>/cache.jsonl --out <补种子目录>
python3 $CORE/pdd.py label --scenario $S --thresholds <面板目录>/s00_thresholds_MC4R-VHH_mol1.json \
         --results '<首轮 glob>' '<补跑 glob>' \
         --requests <首轮目录>/requests.jsonl --requests <补种子目录>/requests.jsonl --csv labels.csv

# 3) 候选池（方案 A 谱系去重）→ S1 双轴输入
python3 $CORE/pdd.py pool --scenario $S --gen-dir <生成 out_dir> --out <池目录> --protocol s1

# 3b) S1 打标：两引擎各跑一次 label（单引擎逐行），再 concordance 做跨引擎同向（守卫默认开）
python3 $CORE/pdd.py label --scenario $S --thresholds <面板目录>/s00_thresholds_MC4R-VHH_mol1.json \
         --engine primary     --results '<Mol-1 glob>' --requests <清单> --csv labels_primary.csv
python3 $CORE/pdd.py label --scenario $S --thresholds <面板目录>/s00_thresholds_MC4R-VHH_opendde.json \
         --engine orthogonal  --results '<OD glob>'    --requests <清单> --csv labels_orthogonal.csv
python3 $CORE/pdd.py s1-concordance --scenario $S --primary-csv labels_primary.csv \
         --orthogonal-csv labels_orthogonal.csv --dualaxis-csv <双轴 per-design.csv> --csv s1_concordance.csv
#    tier: strict_hi/mid/lo（OD 象限 A）/ strict_od_partial（OD 过池线但象限非 A）/ strict_od_fail（OD < 0.363）
#    守卫：strict_* 不满足同向 → SystemExit 点名候选（12-28 事故复盘，见 §5b）

# 4) 几何硬门（二元或三元；对照验证用 --role control；三态 PASS/FAIL/INCOMPLETE）
python3 $CORE/pdd.py geometry --scenario $S --root <引擎输出根> \
         --engine orthogonal --assembly ternary --role control --all-samples --out <几何目录>
```

## 3. 配置要点（完整见 `scenario.yaml`）

```yaml
id: mc4r-vhh
scaffold: {type: VHH, length_range: [105, 130], expected_cys_count: 2}   # 仅保守二硫
target:   {construct: 259 aa, msa: mc4r_unpaired_12289.a3m, pocket: [75, 136, 145]（N123/F184/V193，construct 编号）}
engines:  {primary: Mol-1(cycles 20), orthogonal: OpenDDE-v2（opendde 2.0.0；2026-12-09 用户定稿，v1→v2）, fuse: AlphaFold3（保险丝）}
protocols: {s05: 5s×1, s1: Mol-1+OD 各 100s×1, s3: 50s×1 三元}
scheduling.s05: {initial_seeds: 1, near_margin: 0.0567, near_gate_seeds: 5, promotion_seeds: 5}
calibration.controls: [pos_pn162, neg_nb35, neg_cd3e_c0059, neg_alcam_0011]
geometry.criteria: {max_pocket_min_dist: 15.0, max_binder_rmsd_vs_ref: 4.0, min_contact_recall: 0.5,
                    interpenetration_cutoff: null}
generation.pool: {strategy: lineage_dedup, final_checkpoint: 2, early_checkpoint: 0, survivors: 3, n_branch: 2}
refinement: {enabled: true, position: after_s05, partial_t: [0.1, 0.2], children_per_parent: [3, 4]}
```

- **对照**：pN162 阳性（117 aa，8QJ2 链 D；同骨架但结合模式不同 → 轴二门主用背景项）；
  Nb35 阴性（138 aa，8QJ2 链 N，Gs 稳定体）；anti-CD3E / anti-ALCAM VNAR 阴性。
  ⚠️ 旧 `*ctrl_pn162*` 文件装的是 Nb35，禁用。
- **TPP（2026-12-09 定稿）**：激动剂、人 MC4R；鼠/大鼠交叉反应仅探索；选择性优先 ≥100×、
  30–100× 复核、<30× 淘汰；湿实验第二轮优先。

## 4. 验证状态总览

| 环节 | 状态 | 依据 / 缺口 |
|---|---|---|
| 场景注册 + `validate` | **已完成**（2026-12-09） | schema + 语义校验通过；仓库与安装镜像同步 |
| 对照读数 | **可复用** | 与 mc4r-vnar 校准输入逐字节一致（pN162 0.8967 / CD3E 0.2085 / ALCAM 0.1337，Mol-1 5 seeds）；Nb35 需补 5s×1 |
| VHH 阈值表 | **已完成并接受**（12-09） | 弃置 0.318 / 复核 0.407 / 池下限 0.293 / 轴二 0.428；分离度 +0.587；背景 = 10 月面板 17 设计 × 5 seeds；P2 用 RFD4 VHH 池刷新后复核 |
| OD 判别力 | **已完成，定稿 v2**（12-09） | v2：阳性 vs 背景 AUC 1.000、gap/IQR 5.03、跨运行 SD 0.0011；v1：AUC 0.774（偏弱）。局限：Nb35 阴性在 v2 下位于背景 P77 → v2 绝对值不作弱结合排序 |
| 十月 VHH 重判 | **已完成**（12-09） | 17 条在 Mol-1 + gate v2 下 0A/12B/0C/5D；oct_vhh_0030 双引擎登顶（Mol-1 中位 0.850 / OD v1 max 0.847） |
| CDR 设定 | **已更正**（12-09） | 官方示例占位 = CDR1 13 固定 / CDR2 9–10 / CDR3 12–21（此前「CDR3 固定 13」系误读） |
| 生成配置 | **已完成**（12-09） | `vhh_beam_final.yaml`（clip 按 VHH smoke 重标：hydrophobic 20→10）/ antibody ckpt preview 加载通过 |
| S1 双轴 + 几何 | **已完成**（12-22 → 12-28 守卫升级） | 100+100 seeds/设计；ipSAE 分级；几何硬门 → 56 入围 → 剔 1（游离 Cys）→ S3 送检 55。**12-28 守卫**：`gates.s1.od_pool_floor 0.363` + `require_od_quadrant_a: true`，`pdd s1-concordance` 回归守卫；旧 tier 只检主引擎 → OD 象限 C 候选漏进 P6，人工审计拦下后补入门线（见下「教训」） |
| S3 三元 | **已完成**（12-26） | Mol-1 三元 mol dialect 1,400 seeds（25 strict_hi + 3 对照 × 50）：28/28 激活态全过（无区分度）、20 候选有接口信号、5 个贴 Gs 拦截；三标准排序 + ipSAE（pN162 三元 0.223 基线）→ A 组 15 |
| S3.5 消融 | **已完成**（12-26） | 6W25 非活性模板 25s×1：15 候选 + pN162 全部保持（Δ vs S1 ≤±0.03）；α-MSH 肽参照 0.905（AF3 时代 0/125 坍缩 → 引擎相对化） |
| S4 能量 | **已完成**（12-26） | Germinal FastRelax mean4；pN162 锚 8 观测 −70.44±5.04；13/15 候选优于锚；HIGH_VAR 13/15（体系本征） |
| liabilities | **已完成**（12-26） | 3/15 新糖基化 REMOVE（含 S3 #2）；13 PASS；MHC-II 正式评估待湿实验前 |
| P7 名单 | **已定稿**（12-28） | 15 → 剔 liabilities 3 + OD 非同向 3 = **9 个全部两引擎同向**；核心 6（TIER_A：能量 mean4 ≤ −80 或 STABLE）+ 备选 3；湿实验包（蛋白 / E. coli 核酸两版 / 结构四件套）已交付 |
| S3 pair 门 | **待校准** | Mol-1 标尺三元对照面板未重建（本轮用 pN162 三元 ipSAE 0.223 作相对基线） |
| 功能读数 | **待实验** | 计算只给组装与姿态判断；激动表型由 cAMP 读数支持；G10 复盘待第一轮数据 |

## 5. 局限与风险

- 背景在 P2 前为异源（10 月面板来自 AnewOmni/boltzgen）→ 阈值表 provisional，只做分层不做淘汰性判定。**P2 后已用 RFD4 VHH 池刷新（12-21）：s05 0.493/0.684、s1 0.433/0.732。**
- Mol-1 对 de novo VHH 的三元可读性未验证；任何多链链对读数必须配几何（门控过 ≠ 姿态对）。**12-26 实证：三元 mol dialect 可读（1,400 seeds 全链组装），但激活态指标 28/28 无区分度——三元读数能筛「不组装/贴 Gs」，不能单独区分激动强弱。**
- 几何门 `min_contacts` / `min_buried_sasa` / 表位一致性未标定；`interpenetration` 只报告。
- 引擎跨运行不可复现（另一场景实测运行间 SD 中位 0.0121）：小于该量级的差异不得当作信号。
- **姿态多样性**：9 个出组候选受体侧接触指纹 Jaccard min 0.57 → 单一姿态簇；主交付「≥3 独立簇」未满足，P7 不受阻但如实报告；扩展需新热点集/摆位。
- **S4 能量分辨率**：锚 std 5.04、候选 std 2–6 REU → ±5 REU 内的排名差异不作信号；TIER 线（−80）是分层口径非硬门。
- **消融区分度弱**（Mol-1 下全员保持）：S3.5 在 Mol-1 口径下只对「明显坍缩」有否决价值。

## 5b. 教训（2026-12-26/28 审计，均已落为核心代码或配置）

| 事故 | 根因 | 修正 |
|---|---|---|
| h-NbBCII10_r0_rep7_lin1（OD 中位 0.331 = 三阴性上限）以 strict_hi 进 P6 | tier 逻辑住在外部项目脚本，只检主引擎 iptm/ipSAE；OD 只要求姿态收敛；print 标签写「both engines」与代码不符 | 核心 `concordance.py` + `s1-concordance` 子命令 + 回归守卫；`gates.s1.od_pool_floor` / `require_od_quadrant_a` 入 schema；selftest [11] |
| 两个 OD 象限 C 候选（0.647 / 0.566）也进 strict_hi | `od_pool`（过背景 P80）只是「非阴性」，不是「同向」 | `engines_concordant` 升级为 **OD 象限 A**；象限 C → `strict_od_partial` |
| 「框架有突变」误判 | ANARCII 亲本比对：官方模板是 86 aa 压缩版（CDR 塌缩为单 X），IMGT 对位在 40/55/66 产生伪错配 | 直接序列等式（候选 = FR1+CDR1+FR2+CDR2+FR3+CDR3+FR4）15/15 框架同源 |
| `epitope_class="membrane/cyto"` 误导 | 该标签 = 主导足迹落在注释可及区 <25%（区域注释口径），非几何膜侧 | 几何 `epitope_side`（两引擎 extracellular）才是 gate v2 判据；标签待改名 `footprint_region_class` |
| S4 脚本一启动即崩 | `PYTHONPATH` 指向 /data/Tools 的 py3.6 编译版，盖掉 env 内置 r387 | 不设 PYTHONPATH；conda env 内置即 r387 |
| Mol-1 模板输入崩 | `--use_template true` 无条件要求 kalign；无 MSA 链触发 hmmsearch | mol1 env 装 `kalign3=3.3.5` + `hmmer`；每条链都带 query-only MSA |
| 位点避让版卡死 | 两个 KpnI 单点替换互相产生新位点 | 联合替换（两处同时改） |
| liabilities / 打包脚本都是项目一次性产物 | 判据集与两个战役相同、输入输出各异，靠人工适配 | **v0.10.2 收编为核心命令**：`pdd liabilities`（本场景 `liabilities:` 段配置；P6 的 16 条对拍全部一致）与 `pdd wetlab-pkg`（`--codon-table` 指原表可复现本包；位点避让双链检测 + 单→双密码子联合，不再手工处理）；详见 core/README |

## 6. 文件

| 文件 | 用途 |
|---|---|
| `scenario.yaml` | 唯一配置来源 |
| `sequences/target_construct.fasta` | MC4R 构建体 259 aa（与 mc4r-vnar 同一份） |
| `sequences/gs_ternary.fasta` | Gα/Gβ/Gγ（189/337/55 aa，取自 7PIU） |

RFD4 beam 实战手册暂沿用 `../mc4r-vnar/playbook.md`（命令级通用；VHH 差异只在本文件与 `extras` 声明）。

# 场景：TNFR1 × VHH（`tnfr1-vhh`）

亲和力成熟：五引擎突变文库 + 级联漏斗 + 三源融合排名交付。
本目录是该场景唯一的差异化配置来源。

## 1. 这个场景做什么（映射到统一的 S0–S4 词汇）

| 统一级联 | 本战役阶段 | 核心是否执行 |
|---|---|---|
| S0 生成 | 阶段 0 FR 溯源 → A 热点扫描 → B 五引擎文库 → B6 统一池 | 否（`generation.routes` 声明 + `extras` 承载细节） |
| S0.0 校准 | C0 WT 基线（20 seeds） | 部分（`calibrate` 在此只作分布诊断） |
| S0.5 triage | C3 liabilities（零 GPU）→ C0.5 全池 5s×1 双轴 | 否（C3 序列扫描）/ 是（C0.5 读数解析） |
| S0.8 精修 | — | **未使用**（B4 只跑 inverse_folding；partial diffusion 从未真跑） |
| S1 精筛 + 正交 | C1（25–100s×1，wilson_lb≥0.5 + 表位 Jaccard gate）+ C2（OD 25s×1） | 是（协议与引擎已声明） |
| S2 sanity | — | — |
| S3 三元 | — | 不适用（非 GPCR） |
| S4 能量 + 交接 | C4 双能量（弃 MD）+ C4.5 合规 + C5 ESMFold2 终检 + 融合排名 + 独立终审 | 否（`gates.s4` 与 `extras` 承载） |

核心不认识的专有阶段（FR 溯源、热点扫描、三约束文件、赛规合规、独立终审）全部放 `extras`，
**不会被静默忽略**：`validate`/`show` 会显式列出。

## 2. 怎么用

```bash
CORE=../../core; S=.
export PDD_WORKSPACE_ROOT=/path/to/workspace  # 替换为实际工作区根目录

python3 $CORE/pdd.py validate --scenario $S
python3 $CORE/pdd.py show --scenario $S --json | head -60

# C0.5 首轮1 seed；同序列别名不重复提交，已有相同输入+seed 用 cache 复用
python3 $CORE/pdd.py schedule --scenario $S --protocol s05 --candidates <id,sequence.csv> --out <首轮目录>
# 引擎完成后用 cache --requests ... --results ... 登记；再次 schedule 时传 --cache <缓存>/cache.jsonl，
# 达 WT 锚复核线者补至5 seeds。晋级依据直接读 gates.s05 的正式门，**不需要 --thresholds**。
# 本场景无候选内 seed-SD 估计，不启用 near_gate 带宽；不得借用 MC4R 的 0.0567。
python3 $CORE/pdd.py cache --scenario $S --protocol s05 --engine primary \
       --requests <首轮目录>/requests.jsonl --results '<结果 glob>' --out <缓存目录>
# 候选级打标（首轮+补跑按「候选 × 输入指纹」归并；seed 为统计单位；缺结果 → INCOMPLETE；补跑未齐 → PENDING）
python3 $CORE/pdd.py label --scenario $S --thresholds <已接受的阈值表> \
       --results '<首轮 glob>' '<补跑 glob>' --requests <首轮>/requests.jsonl --requests <补跑>/evaluation.jsonl
# ⚠️ 补跑轮传 evaluation.jsonl（含已复用的历史 seed + 新提交）；只传 requests.jsonl 会漏算复用的 seed
# 历史复用只认清单登记过的 result_path：结果范围里同名同 seed 但未登记的文件计入 n_unregistered 并忽略
# ⚠️ 全部命中缓存时 schedule 会写出空 requests.jsonl：显式传空清单只报「无计划作业」，不会退回按作业名扫描
# ipSAE（v0.9.12，只报告、未设门）：scenario 的 geometry.ipsae.report=true → labels.csv 多出 median_ipsae 列
#    （variant=max，与 C0 基线脚本同口径）；Mol-1 须以 --need_atom_confidence true 运行才有 full_data PAE，
#    没有的结果该列留空、不影响标签。要启用第二轴须在 gates.s05 填 ipsae_discard / ipsae_review（人工定线）

# C0.5 全池分布诊断（WT 锚定线在 gates.s05，source=manual；派生表只作诊断，status=provisional 属预期）
python3 $CORE/pdd.py calibrate --scenario $S --out <面板目录> \
       --controls-root <WORKSPACE_ROOT>/TNFR1-SDAbs-design/outputs/mol_c0 \
       --engine primary --protocol s05
# 对照按自身 seed_list（99001）过滤，不被协议 seeds 预过滤；清单 seed_source=seed_list 可核

# 几何门未启用（本场景 pose/表位判据由 C1 承担）
python3 $CORE/pdd.py geometry --scenario $S --root <输出根>   # 会提示 enabled=false
```

## 3. 配置要点

| 字段 | 本场景取值 | 为什么 |
|---|---|---|
| `scaffold` | VHH / ANARCII `vhh` / 110–130 aa | 母本是**非经典 VHH**（hallmark V42/G49/L50/W52）；VHH-only 119 aa |
| `scaffold.qc.max_identity_to_reference` | 0.70 | 赛规新颖性：CDR-only identity ≤70%（标记不剔除） |
| `target.construct` | TNFR1 ECD 30-211（182 aa） | 与 P2 1:1 = 119+182 = 301 aa 吻合 |
| `target.msa` | `inputs/msa_capped/TNFR1_ECD_30-211.a3m`（4097 条） | 三引擎共用 cap 4096，保证可比 + 防 24GB OOM |
| `assemblies.binary` | P2（1:1） | C 阶段主体系 |
| `assemblies.extra.p1_2to2 / p3_2to1` | 1056 / 874 aa | ⚠️ 链 id 与取向须与历史输入核对；OD 在 P1 OOM |
| `engines.primary` | Mol-1（mol1 布局，双层 `<job>/<job>/seed_*/`） | C0/C0.5/C1；**必须加 `--need_atom_confidence true`** 才有全 PAE |
| `engines.orthogonal` | OpenDDE | C2 top1000 × 25s×1；OD 默认存 full_data |
| `protocols` | s05=5s（C0.5）、s1=25s（C1 起步）、s1_deep=100s、c2_orthogonal=25s、c0_baseline=20s | seed_root 87231 |
| `calibration.controls` | 只有 WT 锚（`p2_1206_c0smoke`，seed_list=[99001]） | 本战役**没有**无关靶点阴性对照；对照按自身 seed 集过滤 |
| `calibration.background` | `mol_c05` 全池（7144），`dedup_by: job` | 定线用 WT 锚 + 池内分位，不是 §7.6 的背景分位阈值表 |
| `gates.s05` | 弃置 0.9511 / 复核 0.9515（WT mean−2σ / mean−1σ） | **晋级依据**（schedule 直接读）；WT σ 极窄（<0.001）→ 幸存率 <5% 时必须改池内分位定线 |
| `scheduling.s05` | 首轮1 seed；达复核线补至5 seeds；无近门带宽 | 降低全池初始算力；无候选内 seed-SD，不借用其他场景数值 |
| `geometry.enabled` | **false** | pose/表位判据由 C1 的 wilson_lb + 表位 Jaccard gate 承担 |
| `generation.routes` | LigandMPNN / AntiBMPNN / IgGM（primary）、RFD4（optional）、AnewOmni（**disabled**） | B5 已彻底关闭 |
| `refinement.enabled` | false | partial diffusion 从未真跑 |

## 4. 已实测结论

| 项 | 数值 |
|---|---|
| C0 WT 基线 | ipTM **0.9519±0.0004**（与旧锚 0.952 复现一致 = 协议可复现）；ipSAE 双轴线 0.9087 |
| 模板 | `od_P2_1206_seed_87239.cif` ipTM 0.964/0.966、ipSAE(max) 0.936、ipSAE_d0chn 0.973（210 seed 全局最高） |
| A0 热点 | 模板 paratope 16（≥2 原子 15）/ epitope 12；vs 三引擎共识 Jaccard **0.938** |
| A1 丙氨酸扫描 | WT relax 0.892 Å、dG_separated −53.05 REU；阴性对照 \|ΔΔG\|≤1.56；ΔΔG-接触原子数 Spearman 0.548 (p=0.028) |
| A0+ 多构象 | 61 构象；27/28 位双阈值(4.5/5.0 Å) 频率=1.0；界面总埋藏 ~640 Å² |
| C0.5 / C1 | 全池 7144/7144 收官；C1 近饱和（PASS 1341/1343）→ 排序判据留给 C2/C4 |
| B5 AnewOmni | 锁位违例 259/259；HCDR1-only 补救经用户裁决放弃 → 彻底关闭 |
| 体系 | P1（2:2，1056 aa）OD 不可行（OOM）；P3（2:1，874 aa）全局 ipTM 被柔性铰链稀释（1206 0.39–0.43 / 1208 0.42–0.54）→ 须 chain_pair_iptm 分解 |
| 交付共识 | D107E 48/49 + Y108H 46/49 = 亲和主驱动推断 → SPR 单点/双点建议序 |

**结论口径**：以上全部是结构预测读数与序列层面的推断，支持的是组装/姿态判断与实验优先级排序。
**SPR 之前，任何「亲和增强」表述都只能写成「计算筛选结论 + 实验验证优先级」**，不得当作亲和力结论。

## 5. 局限与风险

- **无阴性对照**、无 §7.6 意义下的阳性/阴性面板：校准锚是 WT 本身 + 池内分位。
- 磁盘已有 `p2_1206_c0` 的20-seed基线，2026-12-08 已与其原输入 `P2_1206_c0.json` 完成20/20缓存核验；
  但当前校准对照仍是1-seed `p2_1206_c0smoke`，不能把二者混作同一协议。纳入正式校准须另改对照声明并复核门值。
- `calibrate` 派生的背景分位表在本场景只作分布诊断（对照单 seed → status=provisional），不驱动晋级、不用于打标。
- WT 历史输入使用完整 binder MSA；当前设计协议为 query-only MSA。即使序列相同，也不得复用该 WT 输入的读数。
- WT σ 极窄使 mean−2σ 线近乎「不低于 WT」→ 必须准备池内分位定线预案。
- P1 体系 OD 不可行；P3 须 chain_pair_iptm 分解。
- 核心几何硬门未启用；表位/姿态判据依赖场景专属的 A0 表位集与 C1 口径。
- **partial diffusion 从未真跑** → 官方定案的增亲和主力路线在本战役缺位；下一轮必须补两路线头对头。
- `partial_t` 语义陷阱：近 1 = 保真、近 0 = 重噪声；历史记录的 0.3–0.5 按官方语义是重噪声。

## 6. 文件

| 文件 | 用途 |
|---|---|
| `scenario.yaml` | 唯一配置来源 |
| `playbook.md` | 亲和力成熟全流程实例手册（命令级） |
| `sequences/target_and_parents.fasta` | TNFR1 ECD 30-211（182）、1206/1208 VHH（119）、1206/1208 VHH-Fc（346） |

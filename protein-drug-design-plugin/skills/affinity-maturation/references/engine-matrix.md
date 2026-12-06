# 突变文库引擎矩阵（约束兼容性 + 选型）

TNFR1 战役五引擎实证 + 历史项目（2D4D2/HCGa1/HER2 冒烟）交叉。选型按**约束可控性**分三族。

## 三族分类

| 族 | 引擎 | 约束形态 | 位点级可控 | 适用 |
|---|---|---|---|---|
| **固定 pose 序列设计族** | LigandMPNN / AntiBMPNN / IgGM | 固定骨架+上下文重设计 | ✅ 完全（固定/允许位集） | 主文库主力 |
| **界面骨架微调族** | RFD4-Proteina（antibody ckpt）：partial diffusion 路线 | annotated CIF（C_CRD 坐标钉/C_SEQ 身份锁/hotspot 锚） | ✅（注解级） | 界面重塑+新接触，**增亲和主通道**；可配 beam search+在环 oracle（CD7 pM 案例路线） |
| **固定骨架序列族（RFD4 路线）** | RFD4-Proteina `inverse_folding` | 同上但骨架 bb_ca t=0 全锁 | ✅ | 只换序列零姿态漂移；奖励退化不宜配束搜索（TNFR1 B4 实用路线） |
| **全段生成族** | AnewOmni | Chothia 整段 CDR mask | ❌ 段级（段内位点排除不支持） | 无锁位需求的 de novo；**约束体系下出局** |

## 逐引擎要点

### LigandMPNN（B1）
- 固定 TNFR1+FR 上下文重设计 CDR；T 梯队 0.1→0.5 控多样性（唯一序列 49→1865）
- 旗标：`--chains_to_design A --omit_AA C --batch_size 128`（301aa 体系 1500 会 OOM）
- 需 6 个权重全家（run.py 统一加载）；零违例合规可达成
- 家族恢复率 20-49%（低）→ 家族先验弱、多样化强

### AntiBMPNN（B2）
- env mlfold；从 example/<自建目录>/ 跑，模型脚本相对路径 ../../Running_AntiBMPNN_run.py，权重符号链接到 example/antibmpnn_model_weights
- 预处理三步：parse → assign_fixed → fixed_positions（HCGa1 先例）
- 高收敛（75 唯一/3000）+ 家族恢复率 92-98% → **共识锚+家族先验校准价值高**，不作多样性来源

### IgGM（B3）
- `design.py --run_task affinity_maturation` 语义 = **单点位扫描**：每 batch 在 fasta_origin WT 上只放 1 个 X 逐位枚举 → 产出是位点×氨基酸频率谱，非组合突变（2D4D2 "640k 样本 158 独特" 真相）
- mask_pos = fasta 中所有 X 位（枚举制）；输入 fasta 双链（抗原置末）
- 高冗余：5k-10k 样本即饱和；分析走 dedup_diff_freq.csv（merge_outputs.py 有 logomaker 空 df bug）
- 频率谱病态收敛（多数位 WT 100% 或单 aa 垄断）→ 有效信息集中 4-6 个多样性位点；与家族实证分歧留给 B6 调和

### RFD4-Proteina（B4）
- 权重：HF `nvidia/RFD4-Proteina` 的 `antibody/rfd4-proteina-antibody-2026-10-30-ema.ckpt`（preview 级未入 release-checkpoints.json；release AE 可配）
- 调用：`rfd4-generate inputs=X.cif hf_ckpt_path=null ckpt_path=<dir> ckpt_name=<ckpt> autoencoder_ckpt_path=<ae> num_replicates=N out_dir=Y`
- 模式：**inverse_folding 主跑**（骨架全固定→长度天然不变，规避 indel 风险）+ 双温层 tsr_k=4 保守 / 2 冲线；partial diffusion 辅跑（界面重塑通道）
- annotated CIF 注解：`condition_CoordinateGroup`（0=固定重原子单刚体组，-1=氢+自由位）/ `condition_sequence`（氨基酸名=锁）/ `condition_hotspot`（标在**抗原**表位原子上）
- gemmi PDB→CIF 两坑：`label_seq_id` 必须手动写（默认 '.' 报 polymer missing）；`label_asym_id` 必须设链名（选择器走 asym，默认 'Axp' 会全落空）
- 输出在模型自身坐标系——固定链 RMSD 必须先叠加再算（直接算 ~130Å 假象）
- 旗标：`'~metrics' compile_lengths=null +generation.dataset.sampling_transforms=null`（保锚点不被重采样）

### AnewOmni（B5，出局案例）
- 机制实证：`antibody.py:42 _extract_antibody_masks` 按 **lig_chains**（抗体侧）整段 Chothia CDR 重采样，fr 侧翼固定——**支持段级 mask 不支持段内位点排除**
- `length_ranges` off-by-one：`gen_utils.py:390 random.randint(l, r+1)` 闭区间——锁 HCDR1=7 要写 [7,6]
- generate.py 权重参数 bug：`--ckpt` 位置错（Confidence object 无 autoencoder）→ 正确 `--confidence_ckpt`
- ANARCI 要 hmmscan：启动带 `PATH=<env>/bin:$PATH`
- Chothia 段↔构体位映射先查清（H1 段是否与主文库位完全重合、段内有无锁位）再决定可救性
- PDBDataset 特征化 ~26min 静默期属正常；产出在 `candidates/{cplx_id}/`（glob 注意排除 pocket.pdb）

## 选型决策树

```text
有位点级锁死约束体系（热点扫描产出）？
├─ 是 → 序列设计族(B1多样性+B2家族锚) + RFD4(冲突变数/界面微调)
│        生成式族(段级) 除非其段边界与放开位完全重合且段内零锁位
└─ 否（整段 CDR 自由重设计）→ 三族全开
```


### RFD4 Beam Search 高级模式（⚠️ 2026-12-03 同事共享：CD7 靶点 pM 级成功案例参数）

我们 B4 只用过 inverse_folding（单次采样+事后筛）；**pM 案例用的是 Beam Search 生成模式**——搜索期实时剪枝，架构差异本质 = **把 C 阶段验证级联压缩进生成过程**：

| 要素 | 设置 | 吸收点 |
|---|---|---|
| 搜索 | `search: beam_width 4 × n_branch 4`，diffusion 60 步，checkpoint 30/45/60 三段渐进奖励 | 早期只用轻量相互作用指标、终点才上重量级 oracle（算力经济） |
| 奖励（WeakInter） | 五类弱相互作用计数各 clip+normalize：hbond(1.0/12) π-stack(1.0/6) π-cation(1.0/4) saltbridge(1.0/4) **hydrophobic(0.8/12 降权)** | **疏水降权防"疏水胶水"假界面**（特异性导向，与我们 Germinal flag 后验同病理前置防） |
| 在环 oracle | `override /metrics/refolding_oracles: af3`：步 60 奖励含 oracle_ppi(ptm/iptm/min_ipae) + **AF3 重折叠 binder RMSD** | "先让 AF3 在环内认可再出设计"——失败设计不出流水线（vs 我们 C 阶段外挂） |
| 终门六条 | hotspot≥0.75(4.5Å/3of4) ∧ ptm_coi≥80 ∧ **min_ipae_coi≤1.5Å** ∧ refold rmsd≤2.5 ∧ 序列零违例(含 binder 无 Cys) ∧ **Y33 OH donor adherence=1.0** | **min_ipae 1.5Å = 界面距离级特异性硬门**（比 ipTM 更几何）；残基级氢键供体定制约束可作分子级设计 |
| 其他 | `recycle_strategy: high/front_loaded`（前载高精度）、num_replicates 2560、`inference_backend: bioir`、save_chain_of_interest | 采样量与批次按硬件适配 |

**适用判断（⚠️ 2026-12-03 用户纠偏后修正，源码级定案）**：

RFD4 **没有"inverse_folding vs partial diffusion 是模式"的二选一**——两者是 `inference_base.args` 下的平级参数、**互斥的两条路线**（`search/vanilla.py:71` 显式 raise）：

| 路线 | 骨架 | 序列 | 适用 |
|---|---|---|---|
| `inverse_folding: true` | **完全锁死**（bb_ca t=0） | 重采样 | 只换序列、姿态零漂移（锁定位体系下的文库扩充） |
| `partial_t_backbone/latent: 0.3-0.5` | **可微调** | 协同生成 | **亲和成熟增亲和主通道**（界面重塑+新接触生成）；CD7 pM 案例即此路线 |

**搜索策略（`search:` 段 beam_width/n_branch/checkpoints 奖励）是独立挂载的正交层**（`generate.py:329 configure_search_strategy_from_cfg`；`beam_search.py` 不感知 inverse_folding）。两条路线都可配 beam search，**但 inverse_folding 下奖励退化**（骨架锁死 → refold RMSD 恒近 0 无区分度，oracle_ppi 仅反映序列侧）——**要发挥束搜索+在环 oracle 的价值，必须配 partial diffusion**。

**亲和成熟的标准做法**（用户定稿）：锁定位（FR/敏感位/抗原）在 annotated CIF 标 `condition_sequence` + 可变位放开 + `partial_t_backbone 0.3-0.5`（CDR 局部动、FR 不动）+ beam search + 相互作用/oracle 奖励。⚠️ 历史：TNFR1 B4 只跑了 inverse_folding，partial diffusion "待空卡补"**从未真跑**——下一轮亲和成熟必须补此对照。参数模板（脱敏）见本节。


### 官方定位细查（⚠️ 2026-12-03 二次核实，源码 + 官方文档 + 官方抗体战役示例）

**问题 1：亲和力成熟的主力是哪条？→ 官方答案是 partial diffusion。**

官方 `examples/antibody_design/README.md` 的 VHH 战役三步法：
```text
① Discover（best-of-N 全新生成：多框架 × CDR 长度 × 热点 patch → 打分留强）
② Scale（ promising 组合放量，聚类 passer 追求多样性）
③ Refine（**partial diffusion**：选簇内 annotated 父本 → 探索邻近设计 → "proliferate passers within a family and potentially improve their metrics"）
```
官方**没有 inverse_folding 的抗体示例**；`partial.yaml` 用 `partial_trajectory_fraction_steps=0.4167`（跑后 42% 轨迹）精修**已生成复合物**（非 oracle 重折叠结构），保留父本热点/靶点/框架条件/实际 CDR 长度。README 能力声明："Partial diffusion to **refine or diversify** existing structures"。CD7 pM 案例（partial + beam search + 在环 oracle）是同一思路的加强版。

**问题 2：IV 在流程中的位置？→ "给定格形状求序列"的固定骨架工具，不是增亲和主力。**

官方 `concepts/partial-diffusion.md`："Inverse folding is the special case where you keep the backbone exactly as given and only redesign the sequence"——适用：已有骨架（解析结构/前轮设计/手工 scaffold），要**新序列而非新折叠**。在本插件流程中的正确位置：

| 流程位置 | 用途 | 说明 |
|---|---|---|
| **B 阶段文库扩充**（TNFR1 B4 实用路线） | 锁定位体系下在固定 pose 上重采样 CDR 序列 | 姿态零漂移、突变数可控冲目标带；与 LigandMPNN/AntiBMPNN 同属"固定 pose 序列设计族" |
| **AnewOmni 式整段 CDR 重生成不可用时的替代** | annotated CIF 位点级放开比 Chothia 段 mask 更细 | TNFR1 约束体系兼容性实证 |
| **不适合** | 增亲和（界面重塑/新接触生成）——骨架锁死时相互作用几何几乎不动 | 束搜索奖励在此路线下退化（refold RMSD 无区分度） |

**⚠️ `partial_t` 方向陷阱（源码级定案）**：用户侧 `partial_t_backbone/latent` 语义 = **近 1 = 几乎不加噪/最保真，近 0 = 重噪声/接近从头**（`_validate_partial_t` 对 `t≥1.0` 报错："conversion divides by 1-t"）。TNFR1 handoff 写的 "partial_t 0.3-0.5" 按**官方语义是重噪声**（大改），若想 CDR 局部微调、FR 不动应取**更高 t 或用 `fraction_steps`**（官方抗体示例 0.4167 = 跑后 42% 轨迹）。另注：inverse_folding 内部 `vanilla.py` 返回 `{"bb_ca": 0.0, "local_latents": 0.0}` 是 `resampled_forward_marginal` 方法的噪声调度键值，**与用户侧 partial_t 语义无关**，勿据此外推方向。


### Beam Search 实战校准（⚠️ 2026-12-06，MC4R VNAR 战役 6 轮实测固化；完整手册见 [rfd4-beam-playbook.md](rfd4-beam-playbook.md)）

- **定性**：设计态 WeakInter beam = "弱但真实"的粗筛。**oracle 外挂对照实验（已完成）**：AF3 / Mol-1 作独立 oracle 评判设计态取舍，认同率 55.0% / 60.9%（Mol-1 输入级 63.6% 显著，AF3 不显著）；Δreward<0.5 两引擎一致看不出差别 → **步 60 换在环 oracle 有实证依据**。KEEP 中位 ipTM 仅 0.29、88% < 0.5
- **可信阈值**：Δreward < 0.5 ≈ 抛硬币，**≥ 1.5 才可信**（65–66%）；~12% 剪枝决定属噪声区
- **clip 必须标定**：冒烟分布取 ~90 分位，放量复核饱和率（暂定常数曾致 18/24 饱和、并列最高分无区分度）
- **步 60 是 6 选 3**（非全出）；终点第 3/4 名并列 35%、差距中位 0.040 → 设计态计数到终点**无区分度** → oracle 接入点定在步 60（只接 60：三点全接成本 ×3，30/45 设计态粗筛够用）
- **标签坑**：search 模式 `metrics_tags` 含 `antibody`/`*_refolding` 任一 → 最终评估拉起 oracle → 无 Apptainer 即崩（`AF3_IMAGE is not set`）；无 oracle 运行用纯设计态标签
- **Oracle 选型（修正）**：在环有效成本两者趋同（AF3 8.5s×3–5 seed 补噪声 ≈ Mol-1 45s）→ **判别力占优的 Mol-1 应优先评估**（输入级 63.6% vs 56.1%），推翻"AF3 快所以选 AF3"；但 ρ=0.336 → 在环只放一个、外挂终筛必须双引擎
- **接入策略：在环做但不急**——外挂 oracle + partial diffusion 已验证可用且便宜（8 分钟 350 变体）；在环增益本质是省算力非提质量，算力非当前瓶颈 → 排为 V1 冒烟（通不通）→ V2 增益实测（值不值）；架构 = 跨进程温 worker + `LocalAF3Oracle` 只重写 `_dispatch_fold` + 必须分卡 20G+18G>24G + pLDDT 经 `_augment_summary_confidences` 补全可用，详见 playbook §5
- **同种子 ≠ 同初始噪声**（批量改变随机数消耗顺序）→ 不同批量不可逐样本配对
- **partial diffusion**（官方抗体流程第 3 步）：14 亲本 × 25 reps 仅 8 分钟；**二硫状态遗传**（全成键亲本→25/25，有游离→0–3/25）；跳号亲本触发 `Batch invariant violation` 不洗白
- **引擎实测**：AF3 ~8.5s/seed vs Mol-1 ~45s/seed（本体系 Mol-1 慢 5 倍）；Mol-1 cycle 不可为提速改（20→10 结果差 0.08）；两引擎 ρ=0.336

## 跨引擎共识判读

- 序列级共识极稀（引擎间序列空间几乎不重叠，B1∩B2 同序 1/7647）→ **共识在位点级**
- 位点共识强度分级：四引擎一致 > 三引擎 > 双引擎；与家族实证一致再加一档（102R→K 双引擎+家族实证 K）
- 分歧位（如保守 D107 vs 换 E）不在 B6 裁决——留给 C 阶段 ipSAE/能量证据裁决

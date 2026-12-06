# RFD4 Beam Search 实战手册（MC4R VNAR 战役 12-03~12-06 固化）

> 唯一真相源：`<WORKSPACE_ROOT>/handoff-RFD4-Proteina.md` §6a-6i。本手册只记**实测**结论；设计态 beam 全程无 oracle。

## 1. 战役结构与真实结论

| 轮 | 设计 | 结果 |
|---|---|---|
| 冒烟 | 单条件 24 样本 | 暂定 clip 大面积饱和（氢键/盐桥各 18/24）→ v3 重标 |
| 放量 | 16 条件 × 25 reps × beam3 × branch2 = 2382 最终 | hotspot_obedience +8.3% vs vanilla；碰撞率持平 |
| **AF3 oracle 外挂对照** | 239 对 KEEP/DROP 同 seed 配对 × 10 seeds | oracle 认同设计态取舍 **55.0%**（seed 级显著）、输入级不显著；KEEP 中位 ipTM 仅 0.29 |
| **Mol-1 oracle 外挂对照** | 同批 | 认同率 **60.9%**，输入级 **63.6% 显著**；两引擎 ρ=0.336 |
| 空 reward | 隔离"框架 vs 引导"贡献 | 冒烟后用户终止，**问题开放** |
| partial diffusion | 14 亲本 × 25 reps | 二硫状态遗传；144/364 有未配对 Cys |

**定性**：设计态 WeakInter beam = **"弱但真实"的粗筛**（与官方文档 "cheap and coarse" 一致）。高置信样本（ipTM≥0.5）比例 7.3%→11.6%（+59% 相对），但 88% KEEP 样本 ipTM<0.5。

### 1.1 oracle 外挂对照实验（6c/6e，本轮核心成果——⚠️ 勿与"在环接入"混淆）

**这是 oracle 实验，已完成**。设计 = 把 AF3 / Mol-1 当独立 oracle，评判设计态 reward 在步 30 的取舍（KEEP vs 最难对照 DROP）是否正确。**它直接量化了"外挂 oracle 相对设计态 reward 的增量"**：

| oracle | 认同率（seed 级） | 输入级 | Δreward<0.5 区 | Δreward≥1.5 区 |
|---|---|---|---|---|
| AF3 | 55.0% [52.9, 57.0] | 56.1% **不显著** | 48–54%（抛硬币） | 65.4% |
| Mol-1 | **60.9%** [58.9, 62.8] | **63.6% 显著** | 48.3% | 65.7% |

三条可操作结论：
1. **设计态 reward 只在差距大时与 oracle 一致** → 步 30/45 用设计态粗筛合理，**步 60 终点必须换 oracle**（6 选 3 在终点并列 35%，设计态计数已无区分度）——这是接入在环 oracle 的**实证依据，非推断**
2. **本体系 Mol-1 比 AF3 更适合作 oracle**（输入级判别力 63.6% vs 56.1%）；但成本反向（45s vs 8.5s/seed，单 seed 噪声 ±0.1–0.17 需 3–5 seed）→ 在环选型 = 判别力 vs 成本的权衡，外挂批量场景 Mol-1 的判别力优势可直接用
3. **两引擎 ρ=0.336**：对群体结论一致，对单候选经常不一致 → 外挂 oracle 筛选也应**双引擎**

**未做的是"在环接入"**（oracle 进 beam 步 60 的剪枝 reward，§5 架构）——两者关系：外挂对照证明了在环接入**值得做**，在环冒烟（V1/V2）是下一步。

## 2. 奖励设计协议（实测固化）

### 2.1 clip 标定（必做，不可照搬他人常数）
1. 冒烟 24 样本取五类计数原始分布 → 上限设 **~90 分位**（而非拍脑袋）
2. 放量后按新分布**复核饱和率**（MC4R v3：氢键 10.7% / 盐桥 16.6% 偏高→建议 6→8 / 疏水 0.1%）
3. 单位不齐：H 键/疏水是**原子对**，π 堆积/π 阳离子/盐桥**仅残基对**——不要跨类比较绝对值

### 2.2 五类权重（同事 CD7 配方，MC4R 验证）
hbond 1.0 / π-stack 1.0 / π-cation 1.0 / saltbridge 1.0 / **hydrophobic 0.8（降权）**——实测剪枝后疏水中位 8 vs 8（被淘汰者）**未被选**，降权有效防"疏水胶水"

### 2.3 可信阈值（双引擎实证）
**Δreward（两分支设计态得分差）< 0.5 ≈ 抛硬币**（AF3 48–54%、Mol-1 48.3%）；**≥ 1.5 才可信**（65–66%）。约 12% 的剪枝决定属噪声区。

## 3. 关键工程坑

| 坑 | 规则 |
|---|---|
| **search 模式标签触发 oracle** | `metrics_tags` 含 `antibody`/`ppi_refolding`/`*_refolding` 任一 → 最终评估拉起 oracle → 无 Apptainer 报 `AF3_IMAGE is not set`。无 oracle 运行必须纯设计态标签：`[design, vnar, ignar, interchain_interactions, hotspot_conditioning]` |
| **步 60 是 6 选 3**（非全出） | `argsort(...)[:, :beam_width]` 对每个检查点含终点执行；此前"6 全出"误读源于 3 个被选中 + 3 个因 `save_criteria` 另存。第 3/4 名**并列 35%**、其余差距中位 0.040 → 设计态计数到终点**无区分度** |
| 每条件产出量 | 终点 = reps × beam_width × n_branch（25×3×2=150，非预告 75） |
| 同种子 ≠ 同初始噪声 | 批量大小改变随机数消耗顺序（3 vs 25 reps 步 30 分支仅 3/13 相同）→ 不同批量**不可逐样本配对**，只能群体分布比较 |
| bsc2 成对重复 | 相邻两支 871/1188 对序列完全相同（去噪后半段收敛）→ 2382 实为 1501 唯一 |
| 判活 | `pgrep -f` 自匹配（四次踩）；可靠法 = 遍历 `/proc/*/exe` 按可执行路径精确识别 + `nvidia-smi --query-compute-apps` |
| 干跑覆盖度 | 必须验到"落盘那一步"（文件类型+数量+可解析）：软链被 `is_file()` 拒、`while read` 把两路径当一个参数 |
| 启动脚本失败不重试 | 共卡外部进程致 OOM 直接跳条件 → 幂等补跑；最终统计只认带 `per_example_metrics.csv` 的目录 |

## 4. 一致性检验方法学（可复用）

目的：设计态 reward 淘汰的分支，独立模型是否也认为更差？
1. **谱系还原**：example_id=`{cond}_rep{R}_bsc{K}_{i}`；步 30 层 6→3 干净可配对，**步 45 层不干净（57.5%）不用**
2. **配对**：单元内 KEEP（最终 reward 最高）vs DROP（步 30 第 4 名=最难对照）；同条件+同 rep+**同 seed 组**（对齐 seed 方差）
3. **指标去重**：二元体系全局 iptm ≡ chain_pair_iptm（100% 相等）→ 独立指标只有 ipTM 与最小 PAE
4. **预声明决策规则**：显著>50% 一致 / ≈50% 无区分力需 oracle / <50% 误导停用
5. **剂量-反应分层** + 按条件分层（检测异质性）+ 双引擎复核
6. 字段坑：本地 AF3 fork **必须 `modelSeeds`**（`--num_seeds` 生成随机 seed 破坏配对）；Mol-1 无 `chain_pair_pae_min`

## 5. Oracle 选型与接入策略（⚠️ 2026-12-06 修正版，基于 6c/6e 外挂对照实证）

### 5.1 两种 oracle 用法（勿混淆）
- **外挂 oracle 对照/筛选**：AF3/Mol-1 作独立评判器，评设计态取舍或筛候选——**已完成且验证有效**（§1.1），当前主线
- **在环接入**：oracle 进 beam 步 60 剪枝直接当 reward（架构见 5.3）——未实施，排为 V2 实测项

### 5.2 选型矩阵（同体系 VNAR-MC4R 二元实测）

| 维度 | AF3 | Mol-1 |
|---|---|---|
| 判别力（输入级认同率） | 56.1% **不显著** | **63.6% 显著** |
| 单 seed 前向 | **~8.5s** | ~45s（置信头 <2560 token 强制 FP32） |
| 单 seed 噪声 | ±0.1–0.17 → 可靠需 3–5 seed | 0.03–0.04 |
| **在环有效成本** | 3–5 seed ≈ 25–40s/候选 | ~45s/候选 → **两者趋同** |
| 环境 | py3.11（与 RFD4 py3.12 异环境 → 必须跨进程） | py3.12（可同环境，但同卡显存需核） |
| 启动开销 | ~3 min（需常驻） | ~4 min（需目录批量/常驻） |
| 循环敏感性 | — | cycle 20→10 结果差 0.08 > 待检效应，**不可为提速改** |
| 两引擎一致性 | Spearman ρ=0.336 → **谁都不能单独作终审** | |

**选型逻辑（修正）**：§8 当时"AF3 快所以选 AF3"的直觉在新数据下**不成立**——在环有效成本两者趋同，此时**判别力占优的 Mol-1 应优先评估**。但在环只放一个引擎（成本），**外挂终筛必须双引擎**。Mol-1 作在环的前置风险：MSA 延迟/worker 被杀暴露于内环（外挂批跑可规避）→ 冒烟时用 `--use_msa false` 或预置 MSA 规避。

### 5.3 在环接入——做不做、怎么做

**判断：做，但分两步，不急。**
- 做的理由（实证）：步 60 终点设计态 reward 失效（6 选 3 并列 35%），该位置换 oracle 收益空间实测存在；88% KEEP ipTM<0.5 本可环内早死
- 不急的理由：① **外挂 oracle + partial diffusion 已验证可用且便宜**（8 分钟 350 变体，官方抗体流程原生组合）；② 在环增益本质是"省算力"非"提质量"——同一引擎环内外评判标准相同，算力非当前瓶颈（beam 全量 3h/8 卡）；**仅当瓶颈是 oracle 调用数时在环才有数量级意义**；③ 增益幅度未实测（V2 前）

**优先级**：主线 = 外挂 oracle（双引擎）→ partial diffusion → 再外挂验证；在环 = V1 冒烟（~1h，回答"工程通不通"）→ V2 增益实测（回答"值不值"）→ 再决定是否进主线。

**架构（跨进程，仿官方 daemon）**：
```
RFD4 (py3.12, GPU_A)                         AF3 温 worker (py3.11, GPU_B, 常驻)
  步60 → 6 候选
  → LocalAF3Oracle(AF3Oracle 子类) ─manifest─▶ 读路径→构造输入→特征化→推理
    只重写 _dispatch_fold          ◀─状态──   → write_outputs → _augment_summary_confidences
```
- 继承 `_build_manifest`/`_finalize_af3_result`/`extract_confidence_metrics`（不依赖容器）
- **pLDDT 可用**：官方 summary 本也无 chain_plddt，是 `_augment_summary_confidences`（`af3_runtime.py:261`）事后从完整置信度文件补的——本地 fork 同样写出完整文件，照搬即可
- 接口核实：`make_model_config`/`ModelRunner`/`run_inference`/`extract_inference_results`/`ResultsForSeed` 同名同构；差异仅 `Input.from_mmcif` 是类方法、无 `fix_standalone_glycans`、`ResultsForSeed` 必填 `full_fold_input`
- 扩展口 = git-ignored `src/rfproteina/metrics/custom_metrics/` + `configs/metrics/custom_metrics/all_custom_metrics.yaml`
- **必须分卡**：RFD4 beam 峰值 ~20G + AF3 ~18G > 4090 24G
- reward 键：`oracle.iptm_coi`/`min_ipae_coi`/`plddt_coi`/`ptm_coi`；AF3 在环需 3–5 seed 取中位（噪声 ±0.1–0.17）
- Mol-1 变体：`Mol1Oracle(OracleMetric)`，`--use_msa false` + 3 seed 中位 ipTM + `chain_pair_iptm`（mol summary 已有）

**V1 冒烟清单 6 项**（单条件 2 reps）：①温 worker 起、oracle 只加载一次 ②管道协议通 ③`oracle.*` 键与手跑一致 ④分卡不溢 ⑤步 60 按 oracle 做 6 选 3（日志 Final beam reward stats）⑥每候选耗时
**V2 增益实测**：同 16 条件，设计态 beam vs 步 60 oracle beam → 外挂 AF3+Mol-1 双引擎；判据 = 高置信率（ipTM≥0.5）从 11.6% 显著提升

## 6. 引擎实测（同体系 VNAR-MC4R 二元）

| 项 | AF3 | Mol-1 |
|---|---|---|
| 单 seed 前向 | ~8.5s | ~45s（**慢 5 倍**；置信头 <2560 token 强制 FP32） |
| 启动开销 | ~3 min 初始化 | ~4 min |
| 循环数敏感性 | — | cycle20→10 **结果差 0.08 > 待检效应**，不可为提速改 |
| 运行间波动 | ±0.1-0.17 | 同配置同 seed 0.03–0.04 |
| 输入级判别力 | 不显著（56.1%） | **显著（63.6%）** |
| 跨引擎 | Spearman ρ=0.336 → **单候选晋级须双引擎复核** | |

Mol-1 作在环 oracle：技术可行但当前无必要——单 seed 噪声 ±0.1-0.17 需 3-5 seed、MSA 延迟/被杀风险暴露于内环；外挂批跑更契合其优势。

## 7. partial diffusion 实测（官方抗体流程第 3 步）

- 配置：`partial_trajectory_fraction_steps=0.4167`（跑后 42% 轨迹）+ `sampling_transforms: null`（保留亲本热点）+ **不设 search 块**；14 亲本 × 25 reps 仅 **8 分钟**（vs beam 每条件 1.5h）
- 输入须是带保存条件的 `*_generated.cif`（列名 `condition_*`），非 oracle 重折叠结构
- 亲本入选：10 seeds **≥8 个 ipTM≥0.5**（非"最大值高"——max 0.63 但 1/10 过线 = 运气）
- **跳号亲本排除**：链 H 残基编号跳号（33→37）触发 `Batch invariant violation`，**不改编号洗白**；AF3 对序列重折叠不检查生成结构坐标质量
- **二硫遗传**：全成键亲本→25/25 保持；有游离亲本→0–3/25 → **亲本二硫状态是变体的决定因素**，再扩散前先过 `cys_pair_check.py`
- 序列同一性中位 91–98%，但**框架区完全不变仅 0–4/25**（冒烟"框架未动"的解读被全量推翻）
- 列表列统计坑：`free_cys` 是列表（`36 108`/`-`），当数值汇总会误报"游离全 0"；一致性检查 `n_cys == 2×n_bond`

## 8. 开放问题

1. **beam 框架 vs reward 引导的贡献未分离**（空 reward 对照终止）——现有证据只证"取舍方向正确"，不等于"相对不做选择有增量"
2. **在环** oracle 从未实测（外挂 oracle 对照已完成，见 §1.1）——步 60 在环换 oracle 的增益仍待 V2 实测
3. partial diffusion 350 变体的 AF3 全量预测未跑（204 输入已建、冒烟 1 亲本通过）→ "变体是否优于亲本 +0.05"待答
4. 10 seeds vs 基线 100 seeds 口径不可比 → "beam 抬高绝对置信"无证据
5. 按条件胜率 41–77% 异质、同骨架两方位角反转 → 外推新骨架/新方位角须谨慎

# 场景：GLP-1R × VHH（`glp1r-vhh`）

**专利代表序列复核与跨引擎比较**：Twist WO2020176678A1 专利 VHH 家族的计算验证、pose/表位分诊，
以及 Mol-1 主读与 AF3 按需复核之间的读数比较。本目录是该场景唯一的差异化配置来源。

## 1. 这个场景做什么

```text
专利 329 条 VHH → 49 条代表（校验报告 + representatives.fasta）
  → S0.0 对照面板（Mol-1 5 seeds：2 阳性 + 1 阴性 → 引擎有效性；AF3 侧 100 seeds 同面板）
  → S0.5 Mol-1 5s×1 分诊（定性 pose；每 job 各自随机 seeds）
  → S1 Mol-1 100s×1 主力 + AF3 100s×1 复核/双轴对照（AF3 10s 快扫作姿态多样性补充）
  → 表位定位（region cache 52 正构口袋残基 + 膜侧几何）
```

引擎分工：**Mol-1 主读**；AF3 作按需复核与双轴对照（插件级口径里 AF3 是备用引擎，本案例是
唯一仍把它纳入正式流程的场景）；OD 在本靶点判别力倒挂，已降级为漂移注记。

## 2. 怎么用

```bash
CORE=../../core; S=.
export PDD_WORKSPACE_ROOT=/path/to/workspace  # 替换为实际工作区根目录

python3 $CORE/pdd.py validate --scenario $S
python3 $CORE/pdd.py show     --scenario $S

# 提交前去重与首轮1 seed（显式 seed_list 见 scenario.yaml；不启动引擎）
python3 $CORE/pdd.py schedule --scenario $S --protocol s05 --candidates <id,sequence.csv> --out <首轮目录>
# 引擎完成后登记（作业名自带输入指纹短标识；改过输入的同名计划登记不上旧结果）
python3 $CORE/pdd.py cache --scenario $S --protocol s05 --engine primary \
       --requests <首轮目录>/requests.jsonl --results '<结果 glob>' --out <缓存目录>
# 再次 schedule 传 --cache 即复用已有 seed。本场景门值未接受 → 不自动判近门/晋级。
# ⚠️ s1 是随机 seed 协议（seeds_mode=any），核心不为其生成计划（scheduling.s1.enabled=false）；
#    多种子深筛仍按项目既有分片脚本运行。

# S0.0 对照输入：每个对照按**所在协议**取 seeds（清单 seed_source 列可核）
python3 $CORE/pdd.py build-controls --scenario $S --out <面板目录> \
       --engine primary --protocol s0_calib_mol1     # 对照各自 5 个随机 seed（seed_list 只绑定本协议）
python3 $CORE/pdd.py build-controls --scenario $S --out <面板目录> \
       --engine orthogonal --protocol s0_calib_af3   # 三个对照都用协议的 87231..87330

# S0.0 阈值表（背景 = 49 候选 Mol-1 5-seed；已排除 scFv/VH 扩展体系）
python3 $CORE/pdd.py calibrate --scenario $S --out <面板目录> \
       --controls-root <WORKSPACE_ROOT>/GLP1R_VHH_design/pred/2-outdir-mol \
       --engine primary --protocol s0_calib_mol1
# 派生表 status=ready / accepted=false → 只能探索性打标；生产门值仍为待接受
python3 $CORE/pdd.py label --scenario $S --thresholds <面板目录>/s00_thresholds_GLP1R_mol1.json \
       --results '<结果 glob>' --allow-unaccepted

# 候选级打标：首轮 + 补跑按候选×输入指纹归并（不给 --requests 则按作业名，兼容多 seed 单作业）
python3 $CORE/pdd.py label --scenario $S --thresholds <已接受的阈值表> \
       --results '<首轮 glob>' '<补跑 glob>' --requests <首轮>/requests.jsonl --requests <补跑>/evaluation.jsonl
# ⚠️ 补跑轮传 evaluation.jsonl（含已复用的历史 seed + 新提交）；只传 requests.jsonl 会漏算复用的 seed
# 历史复用只认清单登记过的 result_path：结果范围里同名同 seed 但未登记的文件计入 n_unregistered 并忽略；
#    一份输入 JSON 含多个 modelSeeds 的历史作业（AF3 对照那种）按 seed 逐条认领，不会因作业名同名被拒
# 清单即预期 seed 集合：排了多个 seed 只回一部分 → PENDING（补跑未齐，不下结论）
# ⚠️ 全部命中缓存时 schedule 会写出空 requests.jsonl：显式传空清单只报「无计划作业」，不会退回按作业名扫描
# ipSAE（v0.9.12，只报告、未设门）：geometry.ipsae.report=true、variant=asym（C6 的 AF3 口径）→ labels.csv
#    多出 median_ipsae 列；AF3 复核结果的 PAE 由 engines.orthogonal.results.full_data_glob 定位；
#    Mol-1 历史批次没有 full_data 的留空。⚠️ 绝对值跨引擎不可比（WT：ESMFold2 0.608 / AF3 0.526），定线须分引擎

# 几何（口袋漂离判据；参照结构待确认链 id 后再启用；--requests 同样按候选归并）
python3 $CORE/pdd.py geometry --scenario $S --root <引擎输出根> --engine primary --assembly binary
```

AF3 输入封装（v1）：核心把 A3M **正文**写入 `protein.unpairedMsa`，`pairedMsa` 为 ""；`build-controls`
落盘后自动按正文校验 query 一致性。部署源码核对（本地 `alphafold3-main.zip` 2025-11-04 版
`folding_input.py`）：内联正文按原文使用；`unpairedMsa` 与 `unpairedMsaPath` 互斥；短于 256 字符且指向
存在文件的 `unpairedMsa` 会被拒绝并提示用 `unpairedMsaPath`。因此 **inline 对 v1/v2 都安全**，是当前入口。
v2 路径模式是备用：`msa_delivery: path` 写**绝对路径** `unpairedMsaPath` + `pairedMsa: ""`（AF3 从 JSON
目录解析相对路径；`pairedMsaPath: ""` 会在官方解析后成为「未设置」）。两种封装只要正文相同，缓存身份相同。

2026-12-09 核对：历史项目 AF3 输入（`pred/1-inputs/af3_jsons/*.json`）本身就是内联形式，其靶点 MSA 正文
与当前 `non_pairing.a3m` 以及核心重建的对照输入三者逐字节一致（sha256 前缀 `8f75918b7fb13dce`）。
官方解析器本地不可运行（需编译 `alphafold3.cpp` 扩展），「官方解析读出的 MSA 与原文件一致」待部署端
一次冒烟确认。**历史结果迁移**：重新 `schedule` 会生成带指纹的新作业名，旧输出通常不能用新清单登记；
要复用旧结果须用 `cache --inputs-glob` 指向**当时实际运行的原始输入 JSON**，同一结果不得再绑给其他输入
（跨缓存来源冲突会在加载时被拒绝）。

## 3. 配置要点

| 字段 | 本场景取值 | 为什么 |
|---|---|---|
| `scaffold` | VHH / ANARCII `vhh` / 105–130 aa | 代表 VHH 116 aa；家族内有超长 CDR3（38 aa）须分段审 |
| `target.construct` | 24-440（417 aa） | 截无序 C-tail；成熟链 24-463 为 440 aa 版 |
| `target.msa` | `…/GLP1R_mature_24-440/non_pairing.a3m`（7141 条） | ⚠️ 历史输入的 MSA 路径指向**目录**，核心写具体文件 / AF3 内联正文 |
| `target.pocket` | 52 残基（构建体坐标） | 取自 `pred/region_cache_glp1r.json` 的 `ortho_construct` |
| `assemblies.fab_control` | A=VH / B=VL / C=受体 | 阳性对照是 Fab，需要独立体系（多链 binder） |
| `engines.primary` | Mol-1（mol1 布局） | 主力 100s×1 |
| `engines.orthogonal` | AlphaFold3 v1（af3 布局，`msa_delivery: inline`） | 按需复核/双轴对照；v1 `unpairedMsa` 必须是正文 |
| `engines.extra.od` | OpenDDE（**降级**） | 判别力倒挂：真激动剂 59-2 中位 0.692 < 弱参照 43-77 0.906 |
| `protocols.*.seeds_mode` | `any`（Mol-1）/ `contiguous`（AF3）/ `explicit`（快扫） | Mol-1 每 job 随机 seeds；AF3 用 87231..87330；快扫 88101–88110 |
| `calibration.controls[].seed_list` + `seed_list_protocols: [s0_calib_mol1]` | 每对照各自的 5 个随机 seed，只对 Mol-1 校准协议生效 | AF3 校准协议改用自己的 100 个连续 seeds，不会误取 Mol-1 seeds |
| `background.strata[].exclude_globs` | `["*scFv-s*", "*VH-s*"]` | 排除 241scFv 与 59-2VH 扩展体系（各 4 片），避免污染 VHH 背景 |
| `scheduling.s05` | 首轮1 seed + 显式5种子池；无近门/晋级规则 | 降低初始算力；正式门未接受，不自动判晋级 |
| `scheduling.s1` | `enabled: false` | 随机 seed 协议无法生成可缓存计划；入口是 s05 |
| `gates` | 全部 `manual` / `null` | **生产门值待接受**；派生表未写回前不驱动补种子 |

## 4. 已实测结论

| 项 | 数值 |
|---|---|
| S0.0 对照（Mol-1 5 seeds） | 阳性 P2_fab5e94 **0.952±0.003**、P1_glp1peptide **0.949±0.001**；阴性 N1_decoy **0.253±0.085** → 分离度极佳，引擎有效 |
| Mol-1 快扫 | 49 候选 + 3 对照 × 5 seeds，260/260 零错误；43-77 在 ECD 顶面肽结合槽最收敛（5 seeds Jaccard 0.92） |
| 读数教训 | AF3 1-seed 出现 12 条零读数 → 5 seeds 挽回 8 条（冠军 2979 0→0.4852）→ 终选级读数必须 ≥5 seeds 取 max |
| 阈值教训 | 绝对阈不可跨靶移植：Jaccard 0.5 对本靶点不可能达成（59-2 自身仅 0.07）→ 一律同分布校准（自身 P25）；rel_depth 0.7 初版误杀 99（ECD 顶正常带 1.07–1.69） |
| 家族药理 | 43/44 家族为拮抗剂 |

以上均为**结构预测层面的组装/姿态读数**；功能结论（激动/拮抗）由对应实验读数支持。

## 5. 局限与风险

- 两个阳性对照（Fab / 肽）与 VHH 设计**都不同骨架且不同结合模式** → 「阳性 −0.10」项不可用，轴二门只能用背景项。
- **生产门值尚未接受**（`gates` 全为 manual/null）；临时派生表仅在 `/tmp`，未写回项目，也不用于自动补种子。
- Mol-1 5 seeds 只够定性 pose + 分诊；正式双轴必须 AF3 100 seeds。
- OD 已降级，不得用作正交门。
- 历史 Mol-1 输入无 `dialect` 字段、MSA 路径指向目录 → 核心生成的输入与历史不完全同形，**首跑须冒烟**。
- 历史 AF3 输入若把 MSA 写成路径（旧核心缺陷），复用旧结果前须核对运行输入/解析产物确认引擎实际读入的 MSA。
- AF3 输出布局双层嵌套且部分体系带时间戳兄弟目录 → 解析出的 job 名可能带后缀，汇总时需归一。
- `scfv_extension` 体系里的 VH/VL 目前是**占位**（用了 5E94 的序列），真正接入前必须换成 241 的序列。

## 6. 待办

- 用核心 `calibrate` 补齐背景分位阈值表（49 候选 Mol-1 5-seed 背景已就绪），人工评审后决定是否写回 gates
- `af3_dualaxis_postprocess.py` 的 glp1r 布局适配（或软链方案）
- 52 正构口袋残基接入几何门判据标定
- `ref_6x18.pdb` / `ref_5e94.pdb` 链 id 确认后填 `geometry.reference`（对照验证）
- AF3 部署端一次冒烟：确认 v1 正文输入被正确解析，再决定是否升 v2

## 7. 文件

| 文件 | 用途 |
|---|---|
| `scenario.yaml` | 唯一配置来源 |
| `sequences/target_construct.fasta` | GLP-1R 构建体 24-440（417 aa） |
| `sequences/controls.fasta` | P2_fab5e94_VH/VL（123/108）、P1_glp1peptide（30）、N1_decoy（109） |

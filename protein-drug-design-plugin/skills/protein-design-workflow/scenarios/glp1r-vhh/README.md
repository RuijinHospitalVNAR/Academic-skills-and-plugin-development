# 场景：GLP-1R × VHH（`glp1r-vhh`）

专利 VHH 家族（Twist WO2020176678A1）的计算验证 + pose/表位分诊 + 双轴四象限。
本目录是该场景唯一的差异化配置来源。

## 1. 这个场景做什么

```text
专利 329 条 VHH → 49 条代表（校验报告 + representatives.fasta）
  → S0.0 对照面板（Mol-1 5 seeds：2 阳性 + 1 阴性 → 引擎有效性）
  → S0.5 Mol-1 5s×1 分诊（定性 pose；每 job 各自随机 seeds）
  → S1 Mol-1 100s×1 主力 + AF3 100s×1 正式双轴四象限（AF3 10s 快扫作姿态多样性补充）
  → 表位定位（region cache 52 正构口袋残基 + 膜侧几何）
```

引擎按**用户指定为 Mol-1 + AF3 双模型**（与级联 v4 的「Mol-1 主引擎 + OD 正交」不同）；
OD 在本靶点判别力倒挂，已降级为漂移注记。

## 2. 怎么用

```bash
CORE=../../core; S=.
export PDD_WORKSPACE_ROOT=/path/to/workspace  # 替换为实际工作区根目录

python3 $CORE/pdd.py validate --scenario $S
python3 $CORE/pdd.py show     --scenario $S

# 提交前去重与首轮1 seed（显式 seed_list 见 scenario.yaml；不启动引擎）
python3 $CORE/pdd.py schedule --scenario $S --protocol s05 --candidates <id,sequence.csv> --out <首轮目录>
# 引擎完成后登记，再运行 schedule --cache <缓存>/cache.jsonl 复用已有 seed。
# 本场景门值尚未接受，不自动判近门/晋级；人工选定晋级者后另用 --protocol s1 制定多种子计划。

# S0.0 阈值表（背景 = 49 候选 Mol-1 5-seed；已排除 scFv/VH 扩展体系）
python3 $CORE/pdd.py calibrate --scenario $S --out <面板目录> \
       --controls-root <WORKSPACE_ROOT>/GLP1R_VHH_design/pred/2-outdir-mol \
       --engine primary --protocol s0_calib_mol1

# 对照输入（AF3 侧用连续 seeds；Mol-1 侧每对照各自随机 seeds，已写在 control.seed_list）
python3 $CORE/pdd.py build-controls --scenario $S --out <面板目录> \
       --engine orthogonal --protocol s0_calib_af3

# 几何（口袋漂离判据；参照结构待确认链 id 后再启用）
python3 $CORE/pdd.py geometry --scenario $S --root <引擎输出根> --engine primary --assembly binary
```

## 3. 配置要点

| 字段 | 本场景取值 | 为什么 |
|---|---|---|
| `scaffold` | VHH / ANARCII `vhh` / 105–130 aa | 代表 VHH 116 aa；家族内有超长 CDR3（38 aa）须分段审 |
| `target.construct` | 24-440（417 aa） | 截无序 C-tail；成熟链 24-463 为 440 aa 版 |
| `target.msa` | `…/GLP1R_mature_24-440/non_pairing.a3m`（7141 条） | ⚠️ 历史输入的 MSA 路径指向**目录**，核心写具体文件 |
| `target.pocket` | 52 残基（构建体坐标） | 取自 `pred/region_cache_glp1r.json` 的 `ortho_construct` |
| `assemblies.fab_control` | A=VH / B=VL / C=受体 | 阳性对照是 Fab，需要独立体系（多链 binder） |
| `engines.primary` | Mol-1（mol1 布局） | 主力 100s×1 |
| `engines.orthogonal` | AlphaFold3（af3 布局，双层嵌套） | 用户指定双模型之一；本项目 AF3 仍在日常使用 |
| `engines.extra.od` | OpenDDE（**降级**） | 判别力倒挂：真激动剂 59-2 中位 0.692 < 弱参照 43-77 0.906 |
| `protocols.*.seeds_mode` | `any`（Mol-1）/ `contiguous`（AF3）/ `explicit`（快扫） | Mol-1 每 job 随机 seeds；AF3 用 87231..87330；快扫 88101–88110 |
| `calibration.controls[].seed_list` | 每对照各自的 5 个随机 seed | 三个对照的 Mol-1 seeds 互不相同 |
| `background.strata[].exclude_globs` | `["*scFv-s*", "*VH-s*"]` | 排除 241scFv 与 59-2VH 扩展体系（各 4 片），避免污染 VHH 背景 |
| `scheduling.s05` | 首轮1 seed + 显式5种子池；近门/晋级规则暂不配置 | 降低初始算力；正式门未接受，不自动判晋级 |
| `gates` | 全部 `manual` / `null` | 临时校准读数未获接受，**未写回生产门值** |

## 4. 已实测结论

| 项 | 数值 |
|---|---|
| S0.0 对照（Mol-1 5 seeds） | 阳性 P2_fab5e94 **0.952±0.003**、P1_glp1peptide **0.949±0.001**；阴性 N1_decoy **0.253±0.085** → 分离度极佳，双引擎有效 |
| Mol-1 快扫 | 49 候选 + 3 对照 × 5 seeds，260/260 零错误；43-77 在 ECD 顶面肽结合槽最收敛（5 seeds Jaccard 0.92） |
| 读数教训 | AF3 1-seed 出现 12 条零读数 → 5 seeds 挽回 8 条（冠军 2979 0→0.4852）→ 终选级读数必须 ≥5 seeds 取 max |
| 阈值教训 | 绝对阈不可跨靶移植：Jaccard 0.5 对本靶点不可能达成（59-2 自身仅 0.07）→ 一律同分布校准（自身 P25）；rel_depth 0.7 初版误杀 99（ECD 顶正常带 1.07–1.69） |
| 家族药理 | 43/44 家族为拮抗剂 |

## 5. 局限与风险

- 两个阳性对照（Fab / 肽）与 VHH 设计**都不同骨架且不同结合模式** → 「阳性 −0.10」项不可用，轴二门只能用背景项。
- **生产门值尚未接受**（`gates` 全为 manual/null）；临时派生表仅在 `/tmp`，未写回项目，也不用于自动补种子。
- Mol-1 5 seeds 只够定性 pose + 分诊；正式双轴必须 AF3 100 seeds。
- OD 已降级，不得用作正交门。
- 历史 Mol-1 输入无 `dialect` 字段、MSA 路径指向目录 → 核心生成的输入与历史不完全同形，**首跑须冒烟**。
- AF3 输出布局双层嵌套且部分体系带时间戳兄弟目录 → 解析出的 job 名可能带后缀，汇总时需归一。
- `scfv_extension` 体系里的 VH/VL 目前是**占位**（用了 5E94 的序列），真正接入前必须换成 241 的序列。

## 6. 待办

- 用核心 `calibrate` 补齐背景分位阈值表（49 候选 Mol-1 5-seed 背景已就绪）
- `af3_dualaxis_postprocess.py` 的 glp1r 布局适配（或软链方案）
- 52 正构口袋残基接入几何门判据标定
- `ref_6x18.pdb` / `ref_5e94.pdb` 链 id 确认后填 `geometry.reference`（对照验证）

## 7. 文件

| 文件 | 用途 |
|---|---|
| `scenario.yaml` | 唯一配置来源 |
| `sequences/target_construct.fasta` | GLP-1R 构建体 24-440（417 aa） |
| `sequences/controls.fasta` | P2_fab5e94_VH/VL（123/108）、P1_glp1peptide（30）、N1_decoy（109） |

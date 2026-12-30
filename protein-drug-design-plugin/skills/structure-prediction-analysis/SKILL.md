---
name: "structure-prediction-analysis"
description: "蛋白质结构预测批量部署与结果分析技巧集（Mol-1/Protenix v2/OpenDDE；AF3 已退役为保险丝）。覆盖多卡部署、MSA 预计算+批量推理两阶段模式（本地 MMseqs2 server）、传输瘦身、以及大规模结果双轴四象限分析（有/无目标 epitope 两种模式）。Invoke when 用户要做结构预测批量推理、多卡部署、MSA 预计算、结果筛选分析（ipTM/姿态聚类/epitope 覆盖）时。"
---

# 结构预测与分析 (Structure Prediction & Analysis)

> 要把多个复合物和突变实验归纳成**靶点侧设计位点**时，转入 [target-hotspot-analysis](../target-hotspot-analysis/SKILL.md)。结构预测分数不用于直接判定激动或拮抗。

本 skill 固化 2026-09 MC2R/MC4R VNAR 设计项目实证 + **2026-11-05 主引擎 AF3→Mol-1 迁移**（13 体系切换验证: r(Mol-1,AF3) ipTM=-0.21 标度不兼容, Mol-1 四基准全面更强且 Apache-2.0 可商用, AF3 CC-BY-NC 退役为保险丝）。
所有命令与参数均有本机实证依据，标注 ⚠️ 的项使用前需再核对；标注 **[待校准]** 的项是 AF3→Mol-1 迁移后失效需重定的阈值。

> **场景化边界（2026-12-07）**：本文件只保留**通用方法、引擎事实与坑**。靶点/骨架特定的
> 数值（阈值表、模板集、构建体、对照序列、判据标定、命令级流程）在
> [`../protein-design-workflow/scenarios/<id>/`](../protein-design-workflow/scenarios/README.md)。
> 下文出现的具体数字均作为**实证出处标注**保留（便于追溯），**不是可直接移植的参数**——
> 换靶点/骨架/引擎必须重标定。几何硬门的判据与实现见
> [`../protein-design-workflow/SKILL.md` §7.8](../protein-design-workflow/SKILL.md) 与
> `core/pdd_core/geometry.py`。

## 0. 何时使用

- 需要对大量候选（几十~几百个 binder 序列）做结构预测批量推理
- 需要多卡并行部署 Mol-1 / Protenix / OpenDDE
- 需要分析大规模预测结果：置信度过筛、姿态收敛聚类、目标 epitope 覆盖筛选

## 1. 总体工作流：两阶段模式

```
阶段一 特征先行 (MSA/featurization)          阶段二 批量推理
┌─────────────────────────────┐        ┌──────────────────────────────┐
│ 同靶点候选共享 MSA/模板      │        │ 每 GPU 一个 runner 进程       │
│ 一次性算好, 嵌入输入 json    │  ───>  │ round-robin 分 job, 互不抢占  │
│ (binder 设计链用空 MSA)      │        │ XLA/TRiton 编译缓存复用       │
└─────────────────────────────┘        └──────────────────────────────┘
                    │
                    v  统一后处理 (第 4 节): 置信度 x 姿态 x epitope 三维判定
```

核心思想：**MSA 是同靶候选间的公共开销**——把 MSA/模板算一次复用到所有候选 json，
推理阶段每卡独立进程跑批量 job；编译产物（jax_cache 等）跨 job 复用。

## 2–5. 引擎部署与双轴四象限详规（按需加载）

| 章节 | 内容 | 按需加载路径 |
|---|---|---|
| §2 Mol-1 / §3 Protenix v2 / §4 OpenDDE / §5 双轴四象限 | 批量推理命令、MSA 两阶段策略、容器与 GPU 注入、双轴后处理参数 | [`references/engines-and-dualaxis.md`](references/engines-and-dualaxis.md) |
| §9 GPCR v4 引擎侧注记 | Mol-1 迁移后标度边界、三元偶联与模板消融注记 | [`references/gpcr-v4-notes.md`](references/gpcr-v4-notes.md) |

## 6. 配套资产索引

| 资产 | 路径 | 作用 |
|---|---|---|
| **Mol-1 主引擎部署** | `<WORKSPACE_ROOT>/Mol-1`（入口 `run_mol.sh`；交接 `handoff-Mol-1.md`） | 2026-11-05 起主引擎（部署/坑/基准全记录） |
| **Mol-1 本地 MSA server** | `<WORKSPACE_ROOT>/Mol-1/msa_server/`（start_server.sh + ensure_server.sh cron 守护） | ColabFold 协议 MMseqs2（uniref30+envdb 615G 本地索引） |
| 双轴四象限分析 | `<WORKSPACE_ROOT>/scripts/af3_dualaxis_postprocess.py` | 标准模式 + targeted 模式主分析（⚠️ mol 布局适配待做） |
| 双引擎交叉 | `<WORKSPACE_ROOT>/scripts/cross_compare_af3_opendde.py` | Mol-1×OD L1-L3 交叉+分歧清单（⚠️ mol 布局适配待做） |
| 区域/正构口袋缓存 | `<WORKSPACE_ROOT>/scripts/build_region_cache.py` → `results/af3_dualaxis/region_cache_*.json` | 实验结构+UniProt 实证的正构口袋/可及残基 |
| 膜侧几何判定 | `<WORKSPACE_ROOT>/scripts/validate_epitope_side.py` | 参考系构建 + binder 胞外/膜/胞内投影 |
| 100-seed 批量输入 | `<WORKSPACE_ROOT>/scripts/build_af3_aneo_100seed_all.py` | 候选枚举→json 批量生成（AF3 dialect；Mol-1 需转换，bench_switch/build_inputs.py 可参考） |
| 传输瘦身 | `<WORKSPACE_ROOT>/scripts/build_af3_aneo_100seed_slim.py` | MSA/模板拆包 75x 压缩（Mol-1 用文件路径共享天然免瘦身） |
| OpenDDE 仓库 | `<TOOLS_ROOT>/OpenDDE-git`（venv 已装, CLI: `.venv/bin/opendde`） | S1 正交 + S3 三元正交 |
| ~~AF3~~（退役保险丝） | `<TOOLS_ROOT>/AF3/alphafold3` + 权重 `<AF3_WEIGHTS_ROOT>` | 仅 workflow §7.5 触发条件时使用 |
| 引擎切换验证数据 | `<WORKSPACE_ROOT>/Mol-1/bench_switch/`（13 体系 Mol-1/OD/Prot-v1/AF3 四方对照 + reseed） | 阈值校准的实证底账 |

## 7. 执行期防线 E1-E5（⚠️ 2026-11-22 增，GLP1R 102 卡欠配事故固化；批量运行期间每次巡检/汇报必过）

教训链：某卡 348 job"让路"后未实际移交（无回执）滞留两天未察觉；验收只数总量（`find|wc -l` 出数即当在跑），把邻项目 3,575 个 cif 误读本项为进度；审计按"每 job 有 ≥1 seed 落盘"判 933 job 全覆盖——**存在性判据掩盖了完备性欠配**。执行期防线与交付防线（下节）同源同严，本体是同一判据在两个生命周期的展开：

- **E1 执行矩阵对账（汇报前固定步骤）**：manifest 全集（job × 应跑 seeds）逐 job 对实跑扫描——每 job 出 `应跑 / 实跑 / 在哪卡` 三列，`实跑 < 应跑` 即红灯。"有 ≥1 seed" ≠ 完成（本事故：八卡遗产让表面全覆盖，实欠 348 job）
- **E2 身份核验泛化（禁总量验收）**：多项目/多对话共用输出目录时，验收必须验**归属**（文件名前缀 ↔ manifest 逐条映射），**禁止 `find | wc -l` 总量出数即验收通过**。同族教训：交付防线第 6 层 8QJ2 链身份——**身份/完备判据缺失会换场景复发，本条是其执行期形态**
- **E3 移交回执闭环**：任务让路/移交他人（或另一对话）必须收到**回执**（对方进程 pid / 任务日志首行 / 输出目录首文件，三选一）方算移交完成；无回执 = 仍归我管，每个巡检周期复检占用状态
- **E4 状态假设保鲜期**："就绪未启动"等状态是**快照非契约**，有效期 ≤ 1 个巡检周期，超时必重验；跨对话协调的唯一可靠载体是共享账本（handoff/执行清单追加记录），用户口头转述不作完成证据

- **E5 结果声称证据化（反幻觉，2026-11-30 增）**：任何"已完成/已跑/已定稿"声称必须附三件套——①产出物路径（`ls` 可验证存在）②**实际计数**（逐 job/逐条数出，禁用退出码/目录数——退出码 0 假成功实证）③**抽样数值回链**（随机抽 3 个数值回原始文件 grep 核对）。声称无证据 = 视为未完成（与 E3 回执同理）。实证：cartfish"结论未落盘"（W42 周报抓获）、"已拍板实为待拍板"状态漂移（GLP1R 11-27）

### 7.1 反幻觉核查清单（AI 编造的 5 种典型形态 + 一条命令检测）

| 形态 | 检测动作 | 实证 |
|---|---|---|
| 声称跑过但无产物 | `ls <目录>` 存在且逐 job 计数 >0（配 E1 矩阵对账） | cartfish 未落盘 |
| 抄旧批次/旧表数字 | 引用数值当场 `grep` 回源表验证 | boltzgen 漏 v2 致 lb 低报 |
| 把注记/估计当实测 | 每个读数必带来源文件路径；无路径数字视为编造 | — |
| 引用不存在的目录/文件 | 引用前 `ls`；时间戳目录按 sample 数取 | GLP1R 实验室版 AF3 布局 |
| 状态声称漂移（"已定稿"） | 声称与 CSV/handoff 实际状态 grep 核对 | GLP1R"已拍板实为待拍板" |

## 8. 交付包七道审核防线（⚠️ 2026-10-13 固化，筛选收官→人工核验前必过）

实战教训链：手抄象限笔误×2 + fasta 计数把注释行算入 + 交付集漏新晋 A + 代表结构断软链 + 新晋候选漏能量。**全部防线程序化，禁止目检代替**：

1. **序列层**：fasta 逐条对**设计输入 json 原文**比对（源头核对，不对中间汇总）；查重复 ID/序列
2. **标签层**：象限/lb/iptm **程序化直出自 dualaxis CSV**，禁止手抄进 fasta/报告；报告-CSV 交叉抽查，内部矛盾=笔误信号
3. **结构层**：结构内 binder 链序列 == fasta 逐条验证；交付前 `ls -L` 全软链实体化（指向远端的软链必断：主机A = `ssh -p <REMOTE_PORT> -i <DEPLOY_KEY_PATH> user@<REMOTE_HOST_A>`，主机B = 同 key 直连 `user@<REMOTE_HOST_B>`（真实地址见本地 handoff））
4. **覆盖层**：gate/阈值变更后**所有批次同版本重跑**（漏批=旧指标混入，boltzgen 批漏 v2 致 3893 AF3 lb 低报 0.29）；交付集 vs 引擎全集数量对账；fasta 计数用 `startswith('>')` 勿用 `count('>')`
5. **能量层（⚠️ 2026-11-23 主口径切换：Germinal relax dG）**：能量主轴 = **Germinal FastRelax 后 interface dG**（协议见 [references/germinal-relax-protocol.md](references/germinal-relax-protocol.md)——max_iter200/constrain_to_start/lbfgs_armijo_nonmonotone/MoveMap bbχ+jump锁/ref2015 + IAM pack 双开 + calc_dSASA 显式，运行时 r387+py3.10）；**pack-only dG 已废弃（2026-11-23 用户定稿：不符合 Rosetta 正确用法——能量评估必须在弛豫结构上做，未弛豫 dG 无物理意义；实证 ρ=0.007、top20 交集 0/20，勿复活。recheck 中的 dG_pre 仅为 relax 前基线中间量，供 delta_dG/flag 判读，不作独立口径输出）**；relax 前后对照出 INTERFACE_LOST/DESTABILIZED/STABLE flag（注记级）+ WT 锚对照 + **能量主读数 = 4 观测均值**（原+3 个 N(0,0.03Å) 文本层扰动 rep；勿用 -run:seed，r387 非法；无 rep 段标 NO_REP）+ **std>2 REU = HIGH_VAR 且参与 tier 分层**（实证 35% 候选 HIGH_VAR，单次 relax 排名不可靠）；MMGBSA（Schrodinger 数值在 out.csv 第 2 行）为观察位非硬 gate；rank 全量重排；双前缀归一化 `'mc4r_'+m.split('mc4r_')[-1]` 防混入
6. **对照链身份层（⚠️ 2026-10-20 增，8QJ2 事故）**：从参考结构取链必须**坐标核验**——在原始沉积坐标中测该链到各伙伴最小距 + 对照 RCSB entity 注释（身份=位置+注释双确认）；**禁止文件名/长度/链字母启发式**。实例：8QJ2 链 N(138aa VHH 长度) 实为 Nb35(Gs 稳定体, 坐标坐 Gα/Gβ 3.1/2.5Å)，真 pN162=链 D(SEQRES 117aa, 坐标坐口袋 2.7Å)——按长度取链导致全部 "pN162 对照" 污染一周后才被发现。同族教训：S1 残基编号身份校验（构建体 147≠BW147）；**一切"身份"假设必须核验**

7. **R 层：独立重算终审（⚠️ 2026-11-30 增，硬门）**：提交表/终选名单/能量排名表/gate 定线记录四类关键产物，交付前**从原始 fasta/json/输入库全量重算**——禁读任何中间 csv/汇总表/handoff 数字；逐数值比对；**独立性要求**：审计脚本不 import 被审管线代码（重写口径）或由无先前上下文的新会话执行。审计记录（维度清单+每维结果+时间+执行者）入 handoff。**无 R 层记录 = 不得称收官、不得提交**。范本：TNFR1 audit_submit.py 7 维 ALL PASS；GLP1R 11-27 全链审核（四指标列与原始 csv 逐一数值相等）
**交付包标准结构**：`shortlist_structures/` = `candidates.fasta`（header：ID+组名+各引擎象限(lb,iptm)+len+dG+rank+mMG+注记，**排序=实验优先级**）+ `od_rep/`+`af3_rep/`（一一对应平铺命名）+ `relaxed_pdb/`；全指标总表（档/骨架/双引擎/双能量/口袋特征）入 handoff。


---
name: protein-design-workflow
description: 蛋白质药物设计端到端工作流编排器。Use when 用户提出跨阶段的蛋白质药物设计任务（如"从序列到 MD 验证的完整分析"、"把这个蛋白的家族、结构、动力学、结合能一起做"）、要确定某任务应该调用哪个技能与什么顺序、要规划多阶段项目的时间线与算力、或需要在本插件中接入新技能/新引擎/新分析工具时。它是本插件的路由层与扩展入口，自身不执行具体计算。关键词：工作流、pipeline、完整流程、任务编排、算力规划、接入新技能、扩展插件。
---

# 蛋白药物设计工作流编排 (Workflow Orchestrator)

本技能是路由层：把用户需求映射到本插件的执行技能，管理阶段间的数据契约与算力排期。配置声明见 [references/workflow.yaml](references/workflow.yaml)（与插件根目录 `workflow.yaml` 同步）。

## 1. 主流水线（五阶段数据流）

```text
[1] family-identification   seq-struct-analysis      输入: FASTA
        │ 输出: 家族归属 + 同源簇 + 结构锚点
        v
[2] structure-acquisition   structure-prediction-analysis
        │ 输出: model.cif + 置信度 (Mol-1 100-seed 批量 / 单结构; 2026-11-05 起 AF3→Mol-1)
        v
[3] structure-analysis      structure-prediction-analysis
        │ 输出: 四象限判定 + 口袋/epitope 几何
        v
[4] md-validation           md-simulation-workflow
        │ 输入: 阶段2/3 结构 + 可选配体 + 质子化态
        │ 输出: prmtop(三道守卫过) + 轨迹 + 稳定性/收敛判定
        v
[5] binding-energy          md-simulation-workflow
          输出: ΔG_bind ± 块平均SEM + 残基分解 (+可选 CpHMD/QM/MM 深化)
```

**数据契约**：每阶段的 inputs/outputs 在 workflow.yaml `stages` 中声明；上游产物即下游输入，格式以各技能 SKILL.md 的"产出清单"为准。

## 2. 任务路由规则

| 用户意图特征 | 路由 |
|---|---|
| 只给序列，问"这是什么/像谁" | 阶段 1 单跑 |
| 有结构/序列，要 AF3 预测或批量筛选 binder | 阶段 2-3 |
| 已有复合物结构，要动力学稳定性/结合模式验证 | 阶段 4（可跳过 2-3） |
| 要 ΔG 定量、排名、残基贡献 | 阶段 4→5 |
| 全新蛋白从零到机制 | 1→2→3→4→5 全链 |
| 阶段 4/5 出现崩溃/伪影/收敛问题 | md-simulation-workflow 的坑清单（§5 + analysis-and-pitfalls.md） |

## 3. 算力排期参考（实证基线）

| 任务 | 资源 | 实测 |
|---|---|---|
| Mol-1 单候选 (175 tok, 5sample) | 1×4090 | ~62s/seed；644 tok ~150s/seed；峰值 4.6-13GB (2026-11-04 实测) |
| Mol-1 批量 | 4×4090 分片 | 13 体系×1seed ~15min (bench_switch)；sample=1 时更快 |
| Mol-1 本地 MSA (uniref30+envdb server) | CPU | 热缓存单链 40s-2min；冷启动 75min 一次性 (2026-11-03) |
| ~~AF3 100-seed 单候选~~ (已退役→保险丝 §7.5) | 1×3090 | 2.5-5h (featurization ~10s/seed + XLA 缓存) — 历史基线 |
| ~~AF3 批量~~ | 7×3090 | 151 候选 ≈ 2.5-4.5 天 — 历史基线 |
| OpenDDE 单候选 100 seed (bf16) | 1×3090 | ~54s/seed，单 job ~91min |
| MD 100ns（~3 万原子） | 1×3090 | 100-200 ns/day |
| MD 500ns×48 体系批量 | 7×3090 | ~4 天（22 脚本调度 + 断点续跑） |
| MM/GBSA 末20ns×100帧 | CPU | ~2 min/体系 |
| MM/PBSA 同采样 | CPU | 15-25 min/体系（慢一个量级） |
| CpHMD 固定 pH 5ns/点 | 1×3090 | 35-48 min/点 |
| QM/MM RC 扫描（34 窗） | CPU 串行 | ~10-15 h（过夜） |

排期原则：GPU 批量用 round-robin 每卡单进程 + UUID 绑卡；共享集群先巡检占用（本机历史：GPU5 为 MD 专用勿占）；长任务 setsid nohup + 终结标记监控。**远端 / 后台长任务的完整执行规范（三验、判活判完成、回传验收、让路、排错索引）见 [`remote-compute`](../remote-compute/SKILL.md)。**

## 4. 扩展接口（如何接入新工具/新技能）

**接入新执行技能**（如 FEP、Markov 状态模型）：
1. 复制 `templates/skill-template/` → `skills/<新技能名>/`，按模板写 SKILL.md（frontmatter 规范：name+description，description 只写触发条件）；
2. 在 `workflow.yaml` 的 `stages` 注册新阶段或挂到既有阶段的 `skill_alternatives`；
3. 在 plugin.json 的 keywords 补触发词；
4. 数据契约：声明 inputs/outputs，尽量复用既有产物格式（prmtop/nc、model.cif、FASTA）。

**接入新引擎**（如 GROMACS 作为阶段 4 备选）：
- 在 md-simulation-workflow/references/md-engine-comparison.md 注册引擎档位与迁移注意；
- 编排层无需改代码——路由按 skill_alternatives 降级。

**质量门禁（所有新技能共用约定，已写入 workflow.yaml conventions）**：
- 官方工具优先；手写脚本先与官方输出比对确认无 bug 再运行；
- 完成判定认终结标记，不信文件存在性；改算法/续跑必失效全部缓存；
- 所有参数标实证来源，未实证项标 ⚠️；每项目独立 handoff.md。

## 5. 阶段间检查点（防错传递）

- 1→2：FASTA 清洁（无 */小写混杂）；家族结论已写入 VERDICT.md。
- 2→3：置信度文件齐备；AF3 输出布局与后处理 `--layout` 参数匹配。
- 3→4：进入 MD 的结构已过质量判定（预测结构 pLDDT/四象限合格）；质子化态有依据（PROPKA 或文献）。
- 4→5：生产轨迹**收敛判定通过**（双判据）；未收敛不排能量计算（否则段间 SD 淹没排名）。
- 5→输出：报告口径统一（末 100ns 窗 + 块平均 SEM + 双口径排名稳健性声明）。
- 收官硬门（5→输出补）：**R 层独立重算终审未过 = 不得称收官、不得提交**（协议见 structure-prediction-analysis §8 第 7 层：从原始全量重算、不读中间产物、独立执行；无终审计录视为未完成）

## 7. GPCR 功能性 binder 筛选级联 Pipeline v4 (⚠️ 2026-11-05 Mol-1 迁移版, 基于 v3 2026-10-18 对照实验校准版)

**2026-11-05 引擎切换 (用户定稿)**: 主引擎 AF3 → **Mol-1** (Apache-2.0 可商用; 抗原-抗体四基准全面超 AF3: FoldBench-AB 75.0 vs 48.8; 本机 4090 快 3-5×; 13 体系切换验证 r(Mol-1,AF3)=-0.21, ipTM 标度不兼容——**v3 全部 AF3 标度绝对阈值对新引擎失效, 均标待校准**); S0.5 triage OD → Mol-1 (更快); MSA 改走 Mol-1 本地 MMseqs2 server (热缓存 40s-2min/链, 详见 structure-prediction-analysis §2)。AF3 退役为保险丝 (§7.5)。OD 角色不变 (S1 正交 + S3 三元正交)。

**适用**: 设计 GPCR 激动剂/拮抗剂 binder 的全链路筛选。核心原则: **效价 (激活/抑制) 判定与亲和力判定分轨** — 亲和看双轴置信, 效价看三元 Gs 偶联, 模板回声用消融排除。详见 structure-prediction-analysis §9。

### 7.1 级联结构 (计算量从小到大, 废候选早出局)

| 阶段 | 体系 | 引擎/seeds×samples | gate |
|---|---|---|---|
| **S0.0 靶点校准面板** | 阳性/阴性对照 + 候选库背景快照 | Mol-1（见 §7.6，每靶点一次性 ~1-1.5h） | **产出本靶点阈值表**（S0.5/S1/S3 全部 ipTM 门），写入项目 handoff |
| S0 生成 | **二元** (binder+受体) | boltzgen/AnewOmni（VHH/VNAR 既有路线，aneomini/boltzgen 战役实证）；RFD4 beam search（新增可选；配置与候选池规则见 [scenarios/mc4r-vnar/playbook.md](scenarios/mc4r-vnar/playbook.md) §5.8 与 [scenario.yaml](scenarios/mc4r-vnar/scenario.yaml)） | — (三元生成归因混淆+成本 1.6×, 禁) |
| S0.5 triage | 二元 | **Mol-1 单引擎** (Ab/Ag 主场), 5s×1 (sample=1, ICC 实证伪重复) | ipTM<弃置线弃; 弃置线-复核线间触发 25s×1 复核。**两线由 S0.0 靶点阈值表给出**（v3 的 0.4/0.65 系 OD 标度仅作结构参考） |
| S0.8 精修（**12-07 用户定稿：移到 S0.5 之后、S1 之前**） | 二元 | **RFD4 partial diffusion**（重跑比例 0.1–0.2，每亲本 3–4 个子代；仅对 S0.5 未弃置的亲本） | **家族 = 亲本 + 全部子代为筛选单位**；子代按同协议复评；原始设计与子代在 S1 用**同一套预声明的门**；S1 每家族只出 1 个代表（子代须 > 亲本 + 噪声阈值且 Mol-1/OD 双引擎同向才替换亲本）。原先放在全部筛选之后 → 无验证基准、无横向对比；**试点不做（12-07 用户决定）**；评估与衔接规则见 [scenarios/mc4r-vnar/playbook.md](scenarios/mc4r-vnar/playbook.md) §5.9 |
| S1 双轴 | 二元 | **Mol-1+OD 各 100s×1** (OD 免模板 AB 正交) | 姿态 dominant + gate v2 (§5)。**聚类池下限与轴二高置信门由 S0.0 阈值表给出**（v3 的 0.40/0.65 系 AF3 标度仅作结构参考）；**ipSAE 否决（可配置，v0.9.30）**：`s1_ipsae` 第三列复用 S0.5 引擎 × 体系线判三态，`gates.s1.ipsae_veto` = drop（默认，仅弃置级否决）/ review / off；非 PASS 候选无论策略都留痕。**两引擎同向（v0.9.35，2026-12-28 用户定稿「只留同向」）**：`pdd label` 是单引擎逐行打标、无跨引擎 join，必须另跑 **`pdd s1-concordance`**（读两引擎 label 表 + 官方双轴 per-design 表）产出 `engines_concordant`（= 双引擎姿态收敛 both_strict ∧ OD 象限 A）与 tier：`strict_hi/mid/lo`（同向）/ `strict_od_partial`（OD 过 `gates.s1.od_pool_floor` 但象限非 A，置信不足）/ `strict_od_fail`（OD 中位 < od_pool_floor，读作非结合）；**回归守卫默认开**：strict_* 不满足 OD 同向即报错退出。事故来源：MC4R VHH 战役 strict_hi 只检主引擎 iptm/ipSAE，OD 象限 C 候选（含一个 OD 中位 = 三阴性上限）一路进 P6，靠人工审计才拦下（见 scenarios/mc4r-vhh/README.md「教训」） |
| S2 sanity | 二元 | — | 能量伪影只 flag 不排序 (dG>+20 REU); binder↔Gs 冲突预检 |
| S3 三元效能 | 5 链 (+Gα/Gβ/Gγ) | **Mol-1 ≥50s×1 主读 (⚠️ 初期与 OD 20s×1 双读并行, 'AF3 唯一可读 de novo' 结论对 Mol-1 未验证)** | **gate = 联合组装占比** (pair(A-B) 与 pair(R-Gα) 门由 S0.0/对照面板给出; BC-only=伪影)。⚠️ 确认 Mol-1 summary 有无 chain_pair_iptm, 无则从 PAE 算。**S3 不看 OD**——三元只有主引擎口径，主引擎假阳性在 S3 不会暴露（三元读数会「自洽地」高），所以 S1 的 OD 同向门是唯一能拦单引擎假阳性的位置 |
| S3.5 消融探查（可选） | 二元仅非活性模板 | 25s×1 | **单向 assay**：通过=强内在激活证据（加分项）；失败不结论。⚠️ **引擎相对化（2026-12-26 Mol-1 实测）**：AF3 下 α-MSH 坍缩 0/125、0094 0.324；Mol-1 下 α-MSH 肽参照保持 0.905、15 候选全部保持（Δ vs S1 ≤±0.03）——**消融绝对读数只可同引擎内比**，Mol-1 的「通过」≠ AF3 口径的「通过」；Mol-1 下本 assay 的区分度弱，判读只走「相对各自 S1 中位是否坍缩」。Mol-1 模板方言 = 链级 `templatesPath` 指向 JSON（`[{mmcif, queryIndices, templateIndices}]`，与 AF3 链级 templates 数组同构，可从历史 AF3 输入直接提取），**不跑对齐、不受日期过滤，但 `--use_template true` 无条件要求 kalign 二进制在 PATH**（conda `kalign3=3.3.5` + `hmmer`，否则无 MSA 链会触发模板搜索报错）；模板 indices 是 SEQRES 坐标系（用 ATOM 出现顺序验证会误判 17/176） |
| S4 能量+交接 | — | **Germinal relax dG 主轴**（pack-only 已废弃：能量评估须在弛豫结构上做，ρ=0.007 实证）+ MMGBSA 观察 | structure-prediction-analysis §8 交付防线 + §7 执行期 E1-E5。**主读数 = mean4**（原 dG_post + 3 个 PDB 文本层 N(0,0.03Å) 扰动起点 rep；勿用 `-run:seed`），`std4 > 2 REU = HIGH_VAR` 注记级分层；**WT 锚必带且先双 seed 冒烟**——GPCR 膜蛋白界面本征方差大（pN162 锚 8 观测 std 5.04、候选 13/15 HIGH_VAR），锚自身高方差时升 8 观测作参考带，候选「优于锚」须以锚带宽衡量而非硬线；PyRosetta r387 在 conda env 内置（`~/.local` site-packages），**勿设 PYTHONPATH 指向 /data/Tools 的 py3.6 旧编译版**（版本冲突 ImportError） |
| P6 可开发性 | — | 零 GPU liabilities 预扫（**v0.10.2 起核心命令 `pdd liabilities`**：场景 `liabilities:` 段配置 reference=none|wt、硬剔除与注记基序，PASS 子集回写候选 CSV）+ 免疫原性初筛 | 三线合并分层（liabilities PASS ∧ 消融保持 ∧ 能量）：**liabilities 新糖基化 N-X-S/T（X≠P）为 hard-remove**（本轮拦下 S3 #2），Cys 拓扑（VHH 恰 2 Cys）；正式 MHC-II 评估（NetMHCIIpan/IEDB）列湿实验前待办。**姿态簇**：出组候选受体侧接触指纹 Jaccard≥0.5 聚类——主交付「≥3 独立簇」须在此核查（本轮单簇收敛，如实报告）。**审计**：S1→S4 关键数值从原始重算（seed 完整性 / 中位重算 / 跨表一致 / 框架逐位等式）；框架核验用直接序列等式（候选 = FR1+CDR1+FR2+CDR2+FR3+CDR3+FR4，FR 取官方模板）而非 ANARCII 亲本比对（压缩模板 CDR 塌缩为单 X 会产生伪错配） |
| P7 湿实验包 | — | 蛋白 + 密码子优化核酸 + 代表结构（**v0.10.2 起核心命令 `pdd wetlab-pkg`**：最频密码子 / `--codon-table` 复现历史表、`--sitefree` 双链检测 + 单→双密码子联合避让、QC 与 MANIFEST） | 核酸无起始 ATG / 无终止 / 无标签（框架质粒提供）；**两版**：最频密码子版 + 限制位点避让版（同义替换消除常用克隆位点；框架 FR 固有 EcoRI/KpnI 跨密码子位点需联合替换，单点替换会互相产生新位点）；结构四件套 = 三元（ipTM 中位 seed）/ 二元两引擎（ranking 最高 seed）/ 消融代表；QC = 反译 = 原蛋白、无内部终止、结构链数 |

**三元引擎使用细则 (2026-10-21 定稿; ⚠️ AF3 行结论保留为历史参照, Mol-1 待重验)**: 真实/已知序列 → OD 三元**门控**可靠 (已知结合者 5/5 过门; 已知结合 Gs 的稳定体 5/5 摆 Gs 界面), 但**门控过 ≠ 姿态对**: 12-07 用核心几何门重算 OD 真阳性三元 → 受体自身叠合 RMSD 1.32 Å（受体可信）而 **binder CA RMSD 中位 9.56 Å（6.8–10.9）**、链间最小重原子距中位 1.50 Å（0.71–2.03；5 seeds × 5 samples 全部样本均碰撞，sample 为伪重复、有效 seed n=5）、接触复现 25/32（recall 0.78）→ 判据是**取向错误 + 碰撞**，不是接触面缺失。原记「vs 实验 2.7Å」无法从原始数据复现, 口径不明, **已撤回**；原记「实验 22 接触只复现 5–6」同样无法复现（任何截断下复现数 ≥8）, **已更正**, 引用前须重算。数值与判据见 [scenarios/mc4r-vnar/](scenarios/mc4r-vnar/)；de novo 候选主读 → ~~AF3~~ **Mol-1** (原"AF3 唯一可读"系 AF3 时代结论, Mol-1 主读能力需首批候选+实验回验; 已知 AF3 假阴性: 真阳性三元 0/20 —— 机制已定位: AF3 二元 pair(A-B) p50 0.715 (25 seeds, 96% ≥0.5) 而三元降到 0.225、pair(B-C) 0.19 → 三元语境下的组装失败, 不是 binder 不被识别; 读数=组装难易度排序非激动检测); de novo 正交复核 → OD 三元 20s×1 (必须配几何验证, 漂移名单与主读引擎互验); OD chain_pair_iptm=姿态置信≠接触 (已知结合 Gs 者 AB 0.813 但距受体 16.6Å) — 一切多链 pair 必须几何伴随; S3 主 gate = 主读引擎 ≥50s×1 联合组装占比 + OD 正交复核 + **几何硬门**（§7.8）。

**seeds×samples 配置依据 (2026-10-20 ICC 实证, AF3 系架构共性, Mol-1 同构适用⚠️待抽验)**: sample 是伪重复 (与 seed 共享 featurization+模型条件, 仅重掷扩散噪声) — 三元 RG pair ICC=0.993 (组内 SD 0.018); 二元 iptm/pairAB ICC=0.77-0.89 (组内 SD 0.03)。**统计单位=seed**: sample 5→1 省 ~40-50%/seed, 同预算 seeds ×1.8-2; 等预算模拟 (p=0.4): 25s×1 CI 宽度 ≈ 5s×5 一半。历史 5×5 批不重跑, 按 seed 聚合即等价。**插件层面已硬约束**: schema `protocols.*.samples` maximum=1 (写 >1 校验失败), 核心读取固定取 sample 0, `--all-samples` 仅作同 seed 内姿态一致性诊断。

### 7.2 三元判读标尺 (α-MSH 对照校准实测; ⚠️ AF3 标度, **Mol-1 迁移后对照面板必须用 Mol-1 重建一次**)

- **50% 高 pair = 天然激动剂基准** (α-MSH 原生肽 SYSMEHFRWGKPV, 50 samples); 判读档: ≥50% 激动级 / 30-50% 弱激动倾向 / <20% 非激动
- corr(pair,S1)≈0.4-0.5 + 高/低 pair 样本 TM6 差 ~1Å (跨对照与候选一致) → 构象选择信号真实, pair 承载激活信息
- S1 复合分客观化: 熵权法/CRITIC + simplex 扰动扫描 (Kendall τ) + 帕累托前沿双轨; cAMP≥12 点后切 logistic

### 7.3 红线禁令 (对照实验实证)

1. **混合活性/非活性模板的二元 S1 不得作效价结论** — 受体构象跟随模板组成而非 binder (0094 实证: 4 模板 S1 0.842 → 仅 6W25 模板时 0.324, TM6 9.0Å 全闭); **消融是单向 assay** — α-MSH 天然激动肽也坍缩 (S1 0.308, 0/125), 消融失败不能证伪; 仅"超出肽参照的激活尾巴"可作加分项。⚠️ **上述坍缩是 AF3 标度**；Mol-1 下 α-MSH 保持 0.905、候选全线保持——**消融读数跨引擎不可比**，换引擎须带肽参照重做一次再定判读口径
1b. **单引擎 strict_hi 不得入组（2026-12-28）** — 三元（S3）只有主引擎口径，主引擎假阳性在 S3 不暴露；S1 的 OD 同向门（`pdd s1-concordance`）是唯一拦截位。label 三列全 True ≠ 两引擎同向；「姿态收敛但 OD 置信不足」（象限 C）= 两引擎对结合位置一致、对是否结合分歧，恰是正交引擎该发挥作用的场景，不得因姿态收敛放行
2. **多链预测接触数无区分力** — 模型必须摆出所有链 ("Gs 搭上去"是输出假象); 读数用 chain_pair_iptm; 弱偶联体系的 binder-Gs 2-3Å "冲突"是链错位退化, 非真拮抗
3. **三元 S1 只记录不作 gate** (Gs+活性模板把全员压到 0.77-0.80, 基线 0.738)
4. 三元 Gs 链配 MSA (裸序列压低绝对校准; 候选间相对比较不受影响)
5. 肽对照线性化须诚实注记 (丢环化/D-残基 → setmelo/shu 线性版仅差 1 残基, 阴性弱); α-MSH 原生序列是唯一精确标尺; 真肽用 CCD 编码

**工具链**: build_ternary_inputs.py (5 链 json, 顶层 dict+dialect alphafold3) / ternary_postprocess.py / build_ctrl_inputs.py + ctrl_postprocess.py (对照与消融)。链级模板机制: templates 挂 query 链只约束该链自身构象, 链间摆放靠模型训练先验。⚠️ Mol-1 输入用 mol dialect (proteinChain/序列/MSA 路径)。**Mol-1 三元 mol dialect 已实证可读（2026-12 MC4R VHH 战役，1,400 seeds：28/28 体系激活态全过、20 候选接口信号、Mol-1 summary 自带 chain_pair_iptm）**；核心 `engine_inputs` 可直接构造任意链数 mol 输入。Mol-1 模板（S3.5 用）= 链级 `templatesPath` → JSON list（见 §7.1 S3.5 行）。

### 7.4 对照面板 (靶点级一次性资产, 非每批成本)

两级分离: **引擎级 QA** (跨靶点, MC4R 战役 2026-10 已定, 结论永久复用): OD 三元挤掉设计蛋白 binder、AF3 pair 有构象选择信号、多链接触数无区分力、消融是单向 assay — 新靶点不重验 (⚠️ AF3 行结论对 Mol-1 不自动继承, Mol-1 引擎级 QA 待首批重验)。**靶点级标尺** (每靶点一次性, ~1-2h): 天然激动肽定 pair 基准 (MC4R: α-MSH 50%) + 拮抗肽定地板 + 二元 TM6 基线一次; GLP-1R 例: GLP-1(7-36) + exendin(9-39)。**⚠️ 2026-11-05 Mol-1 迁移: 现有标尺全部 AF3 标度, 首批候选前必须用 Mol-1 重建靶点级标尺 (对照面板重跑一遍, 引擎级 QA 同步重验)**。**重跑触发仅四项** (日常批次零对照成本): ①引擎/checkpoint 版本 ②seeds 协议 ③MSA 策略 ④模板集/构建体变更。**同型铁律**: 肽对照不能定标蛋白 binder 构象指标; 肽线性化须注记。
6. **对照链身份层 (2026-10-20 增, 8QJ2 事故)**: 从参考结构取链必须**坐标核验** — 原始沉积坐标中测该链到各伙伴最小距 + RCSB entity 注释双确认; **禁止文件名/长度/链字母启发式**。实例: 8QJ2 链 N(138aa)=Nb35(Gs 稳定体), 真 pN162=链 D(117aa, 坐标坐口袋); 按长度取链致全部 pN162 对照污染 (10-20 修正: `*_TRUE_pn162*` / `*_pn162D_*` 输入 117 aa; 12-07 复核: 输出侧 token 数 957 = 链A 117 + 受体 259 + Gs 898, 身份正确)。同族: S1 残基编号身份校验 — 一切身份假设必须核验。

### 7.5 AF3 保险丝 (2026-11-05 定, 零日常成本)

AF3 日常不再使用 (CC-BY-NC 合规考虑 + Mol-1 实测更强)。**唯一触发条件**: Mol-1 与 OD 双引擎一致判 A、但后续实验阴性 (结构-功能背离) 时, 用 AF3 对该批协议做第三方复核, 判定是引擎系统性偏差还是候选问题。触发时阈值沿用 v3 历史 AF3 标度 (本文件 §7 历史版本与 structure-prediction-analysis 归档段)。

### 7.6 S0.0 靶点校准面板（⚠️ 2026-11-05 用户定稿：每换靶点必做，与三元对照面板 (§7.4) 分立并行）

**原理**: ipTM 分布随靶点/界面类型/链数/token 规模系统性漂移 (实证: 9fm7 0.95 vs VNAR-CD3E 库 0.12-0.79 vs ALCAM 库 0.13-0.79)——**任何固定阈值只在"同靶点同分布"内有效**。S0.5/S1/S3 的全部 ipTM 门由本面板产出，v3 历史数字 (0.4/0.65/0.40) 只作分档结构参考。

**最小校准集** (Mol-1, 总计 20-40 次推理 ≈ 1-1.5h):

| 组件 | 内容 | 预算 |
|---|---|---|
| 阳性对照 | 已知结合该靶点的 binder/天然配体（**有则必须**；无则注记缺位走降级路径） | 1 体系 × 5s×1 |
| 阴性对照 | 无关骨架/已知不结合序列 | 1-2 体系 × 5s×1 |
| 背景快照 | 候选库随机抽 8-10 个 | 各 3s×1 (~30min) |

**阈值产出方法** (定锚规则, 非硬数字):
- S0.5 弃置线 ≈ 背景 ipTM 中位数的 P50-P60；复核线 ≈ P75-P85
- S1 聚类池下限 ≈ 背景 P40-P50；轴二高置信门 ≈ max(背景 P80-P90, 阳性中位 − 0.10)，**其中「阳性 −0.10」项仅在阳性对照与设计同骨架且同结合模式时可用**（否则主用背景项，阳性 −0.10 只作参考；12-07 用户确认）
- S3 pair 门 (GPCR 类): 由 §7.4 三元对照面板给出 (α-MSH 基准等)
- **分离度校验**: 阳性对照中位应高于背景中位 Δ≥0.10 且 rank 进前 20%——不达标 = 引擎对该靶点类型读数弱, 阈值表标注局限 + 候选判读降置信措辞, 不得静默放行
- **降级路径** (无阳性对照): 阈值仅用背景分位 + 库间迁移初值, 注记"未经阳性锚定", 首批实验回验后修正

**产出与归档**: 靶点阈值表 (各线数值+样本量+日期) 写入**项目 handoff**；后续同靶点批次直接引用。

**触发条件** (与 §7.4 对照面板四项一致): ①换靶点 ②换引擎/checkpoint ③seeds/samples 协议 ④MSA 策略。模板集/构建体变更同触发。

**成本注记**: Mol-1 速度使"每靶点校准"可行 (1-1.5h)；AF3 时代同等校准需 1-2 天, 此为 v3 未做全门校准的客观原因。

**已完成实例 — 数值不在本文件**：各靶点的阈值表、样本量与日期写入**项目 handoff** 与对应场景目录
（`scenarios/<id>/`）；本技能只保留规则。**两条可复用教训**：
① **轴二门里的「阳性 −0.10」项只在阳性对照与设计「同骨架 + 同结合模式」时才可用**（同型铁律的延伸；
12-07 用户确认）——否则主用背景项，阳性 −0.10 只作「真结合者水平」参考。核心按对照的
`scaffold` / `same_binding_mode` 字段自动判定并同时写出两个值。
② **噪声决定能不能排序**：设计内 seed SD 中位 → 5-seed 中位 SE ≈ 1.25·SD/√5、亲子差 SE ≈ 1.41×；
100-seed 亲子差 SE 再降一个量级 → **5-seed 级别不做亲子排序**，排序留到 S1。
③ **提交前不再制造完全重复作业；已有重复读数保留合并**：同序列先只派一个代表，再按完整输入+seed
指纹复用结果。`schedule` →（外部运行器）→ `cache --requests` → `schedule --cache`；
不同靶点/链组成/MSA 内容/引擎版本/执行选项绝不因同序列而复用。历史同输入重复读数仍合并，
不用于触发新预测；旧口径「只留先遇到的一条」顺序相关且丢弃测量信息。
⑥ **打标与几何以「候选 × 输入版本」为单位，不以作业名为单位**（2026-12-09 定稿，v0.9.7 收紧）：
`schedule` 按 seed 拆作业、首轮与补跑又是不同作业名，按作业名分组会把一个候选的 5 个 seed 打成 5 条标签。
`label --requests` / `geometry --requests` 按请求清单把作业名映射回候选，按「候选 × 引擎 × 协议 × 体系 ×
**base_fingerprint**」归并，seed 是统计单位。同一候选 ID 改过输入 = 两个输入版本，**分别输出**并告警
（合并会把 0.90/PASS 与 0.20/DROP 混成 0.55/REVIEW）；只传一版清单 = 选定该版本。
**读数聚合与调度共用「同 seed 先取中位，再对 seed 取中位」**：重复运行次数只记录、不参与晋级/近门判断。
**清单即预期结果集合**：已排期无结果 → INCOMPLETE；排了多个 seed 只回一部分 → **PENDING**（补跑未齐，
不下结论；`PENDING`/`INCOMPLETE` 行的 `s1_in_pool`/`s1_axis2_highconf`/`s1_ipsae` 一律为空，不被当作晋级信号；
S1 晋级口径 = 双轴过门 **且 `s1_ipsae` 未被策略否决**（`gates.s1.ipsae_veto`：drop 默认 = 仅弃置级否决，
review = 复核级也否决，off = 不否决；`s1_ipsae` 复用场景 `gates.s05.ipsae` 的同引擎、同体系、同口径既有门线
判三态——**独立验证待完成**；阈值表无 S1 门时整组留空）。**两列 `s1_in_pool` / `s1_axis2_highconf` 是候选级
预筛**（同一个候选级 ipTM 中位数分别对两个门值比较），不是 §5 gate v2 的「主导簇收敛 + 簇内高置信占比」
双轴本身——正式双轴若在外部脚本计算，须按（候选, 输入版本 base_fingerprint, 引擎, 协议, 体系）关联，
未关联的候选保留待判、不得凭预筛列晋级。**三列同一留空口径**：seed 子集 / 未确认旧登记 / PENDING / INCOMPLETE
一律全空。**暂定线**（线节点 `status: provisional*`，如尚未经实验回验的
ipSAE 弃置线）只配宽档策略——ipTM / ipSAE 分歧候选优先送实验，用实验区分度再决定收紧；
首轮单 seed 分诊保留）；整批无结果 rc=1 且旧 CSV/旧几何报告被空表覆盖。
**打标/几何传 `evaluation.jsonl`，不传 `requests.jsonl`**：`schedule` 产出两份清单——`requests.jsonl` 只有
新提交作业（派单 + `cache` 登记用），`evaluation.jsonl` 含**已复用的历史作业 + 新提交作业**。补种子轮只拿
提交清单打标会漏掉复用的 seed（目标 5 个、复用 1 个、提交 4 个 → 4/4）。复用作业的历史结果按
`result_path` 自动纳入读取（历史目录不在 `--results`/`--root` 范围内也不漏算；内容与登记时不一致则拒绝）。
**清单按「引擎 / 协议 / 作业名 / seed」四元组索引**：经 `cache --inputs-glob` 登记的历史作业常常一个作业名下
有多个 seed，按 seed 逐条认领；只有同一四元组对应不同输入指纹才拒绝整份清单。**历史复用只认登记过的
路径**：结果范围里同名同 seed 但不是清单登记的 `result_path` 的文件，计入 `n_unregistered` 并忽略——不会顶替
已登记文件、也不会把读数混进标签；已登记文件缺失沿用缺跑判定（PENDING + `missing_seeds`）。
**结果归属按引擎 / 协议 / 作业名 / seed 四重核对**：放错目录的结果（目录 seed ≠ 清单 seed）不认领、
计入 `n_misplaced` 并注明；`geometry --protocol` 只认该协议的清单作业，同 seed 的其他协议记录不混入。
**重叠 `--results` 按规范化路径去重**（同一文件只计一次，不同文件的独立重复测量保留）。
**显式空清单 ≠ 省略 `--requests`**（全部命中缓存会生成空清单）：空清单只报告无计划作业，不退回按作业名扫描。
作业名自带输入指纹短标识；一份结果只能登记给一个输入（跨缓存来源冲突在加载时拒绝，路径先规范化）；
双引擎共用计划时登记器按引擎/协议筛选清单行，分别登记。
⑦ **阈值表有状态、几何有四态**：`calibrate` 派生表 `status=ready/provisional`、`accepted=false`；
缺对照或分离度未通过的临时表不得驱动补种子或打标，写回场景正式门才算接受（ready 但未接受只能
`label --allow-unaccepted` 探索性标注）。几何判定 PASS / FAIL / **PENDING** / INCOMPLETE——已启用且适用的判据
缺读数标 INCOMPLETE 并附原因；排了多个 seed 但补跑未齐（有作业缺结果文件）标 PENDING，不下结论；
**通过率以全部样本为分母**（解析失败的样本计入、不计为通过）；显式关闭或对当前角色不适用的指标不参与判定。
结果归属按引擎/协议/作业名/seed 四重核对，放错目录的结果不认领。**结构按完整样本编号匹配**：Mol-1/OD 的
多样本目录里只认与本样本编号一致的 CIF（文件名完整编号转整数比较，sample 1 不会拿 sample 10 的结构），
缺本样本 CIF 的样本进入 INCOMPLETE，不拿 sample 0 的结构顶替
sample 1（`--all-samples` 分析不受「只有 sample 0 有 CIF」污染）。
⑧ **MSA 封装跟随引擎**：Mol-1/OD 写 `unpairedMsaPath`；AF3 v1 的 `unpairedMsa` 必须是 A3M **正文**
（写成路径会被当作一条序列），v2 可写 `unpairedMsaPath`（备用：绝对路径 + `pairedMsa: ""` 显式禁用）。
缓存身份按 MSA **正文**哈希，内联与路径只是同一内容的两种封装；旧规则缓存行不再匹配。
**历史结果迁移**：重新 schedule 会生成带指纹的新作业名，旧输出通常无法用新清单登记——应改用
`cache --inputs-glob` 指向当时实际运行的原始输入 JSON，同一结果不得再绑给其他输入。
⑨ **ipSAE 是可选的 S0.5 第二轴，不替代 ipTM**：ipTM 是叠合后的界面位置置信度，ipSAE 直接用 PAE 并按界面残基数
做 d0 归一，对「结合区域是否被模型自信摆放」更敏感——适合在 ipTM 近饱和的池子里拉开区分度、并抓 binder 飘离的
解体型。核心用**官方 ipsae.py 的原样副本**计算（不重写公式，`vendor/ipsae.py`），聚合口径与 ipTM 相同。
**任一轴越线即降级**（取两轴中较差的标签，`s05_iptm` / `ipsae` 两列各留判定）；**缺 PAE 不静默放行**（第二轴启用后
一份读数都没有 → INCOMPLETE；可判 seed 占比低于 `geometry.ipsae.min_seed_coverage`（默认 0.6）→ 同样 INCOMPLETE、
不给 S1 晋级信号，不用少数 seed 凑判定）。**PAE 政策**：引擎声明
`pae_required_min_seeds`（Mol-1 场景统一为 5——**多 seed 协议（≥5 seeds）的运行都要带 PAE 计算**）与
`pae_run_flag`（`--need_atom_confidence true`）：`schedule` 在请求清单逐行标注 `pae_required`、`build-controls`
对 ≥阈值的对照标注，运行端按标注加开关；`cache --requests` 登记时核验 full_data，缺 PAE **拒绝登记**（历史结果走
`--inputs-glob` 只计数告警；登记同时核验 PAE **内容**（`pae`/`token_pair_pae` 为每个元素都有限的非空方阵——
`{}`/损坏 JSON/非方阵/内部字符串与 NaN 登记时即拒）；复用 seed 全部来自旧格式缓存时 schedule 输出
`ipsae_rerun_hint`（哪些 seed 须重新登记 / 补跑）。**ipSAE 线只属于场景 gates**，按「引擎 × 体系 × 口径」绑定（阈值表携带 ipSAE 线会被
`check_thresholds` 拒绝——裸线曾跨体系泄漏）；口径支持 max / asym / **min**（双向取小），`label` 并排输出
median_ipsae_max / asym / min 与 ipsae_variant 列——门线只用其标定口径，**min 与 min−max 差值先作两方向分歧候选
的人工复核列，待命中率数据再评估立门**。**历史复用连同原料核验**：ipSAE 门启用的引擎 × 体系，登记时记录 PAE 与
结构的路径 + sha256，复用时逐文件核验（内容被改、改名 / 删除、解析与登记不一致 → 拒绝打标，防止 PASS ↔ DROP 被
静默操纵；路径比较前统一规范化，相对 `--results` 不误报）。**同名同 seed 的多批复跑登记全部保留**（同 seed 取中位
合并，标签不随清单传入顺序翻转）；**结果归属与核验范围一套规则**（label 与 geometry 共用）：复用文件按登记行
认领（引擎 / 协议不符 → 跳过注明，不顶替本轮未返回的新作业），回退命中须核对登记路径；summary / PAE / 结构的
哈希核验只对**本次选中的引擎与协议**执行（其他协议的文件损坏不中断本次评估）；geometry 的缺失 seed 按
「引擎 × 协议 × 作业 × seed」四元组记账（合并多协议时缺 seed 不被另一协议的结果盖掉 → PENDING 而非假 PASS）；
seed 子集口径（thr 按 seed 记账）下认领按登记行 seed 过滤——缺 seed 的旧式清单行无法确认归属 → 跳过并提示
重新登记（thr 不带 seeds 的旧口径不受影响）；同路径新旧重复登记优先保留带 seed 行（认领顺序无关）；
被跳过的旧记录计入候选完整性——从**清单**统计未确认的旧式计划记录（文件缺失 / 不在读取范围同样计入，
已被新版确认的同路径重复项去除），仍有未确认记录时 S1 晋级列留空；同路径异哈希 = 登记冲突（报错要求选定
一个有效版本）；geometry 缺失记录合成前按已认领路径去重（同路径新旧清单并存不误报缺份）；子集评估 2/2 不再误报 2/5 PENDING
（区分「未选择」与「未返回」），S1 晋级信号保留完整批次要求（子集只给 s05 分诊标签）；
ipSAE 的旧格式缓存跳过是**逐文件**的（同 seed 的有效复跑照常计算）。**旧格式缓存**（只登记 summary 哈希、无原料字段）的
复用作业不参与 ipSAE——未经核验的磁盘 PAE 不可信，label 记 `no_registered_assets`（ipTM 照常复用）、geometry
剥离 full_data，重新 cache 登记后恢复。其余硬约束：**跨引擎绝对值不可比，门线按引擎 × 体系各自标定**；补种子仍只看
ipTM 轴。没定门线时可先开只报告模式（`geometry.ipsae.report`）看分布再定线——跑与定线解耦；结构级硬门用
`geometry.criteria.min_ipsae`。带样本编号的记录只认自己的 full_data，不拿同目录别的样本的 PAE 顶替。
**门线按「引擎 × 体系」分别标定**（`gates.s05.ipsae.<engine_key>.<assembly>`）：同一引擎的二元 / 三元复合物、不同引擎
之间 PAE 分布都不同，一条线只对标定时的那个组合生效；`schedule` 的近门 / 晋级只接受 ipTM 轴的门，ipSAE 永远不驱动补种子。
④ **引擎跨运行不可复现**：同一序列+受体+MSA+seed 在不同 job 读数不同，量级与单 seed 噪声同阶；
`calibrate` 会输出 `between_run_sd_median`，小于它的差异不得当作信号，也不作为反复重跑相同作业的理由。
⑤ **少种子初筛是算力调度选择，不是效率证明**：1 seed 与 5 seeds 的差异不能由一个案例外推。
已接入案例首轮使用 1 seed；MC4R 对近门/晋级候选补至 5 seeds，TNFR1 对晋级候选补至 5 seeds，
GLP1R 因正式门值未接受暂不自动判定。调度不自动淘汰或改阈值，也不声明与固定5 seeds统计等价。

### 7.7 场景配置层（2026-12-07 用户定稿：核心与场景解耦）

**原则**：本技能的 §1–§7.6 只放**通用规则**；靶点、骨架、序列、MSA、模板、引擎与协议、阈值、
判据数值、路径、场景专属业务逻辑的权威配置一律放 `scenarios/<id>/`。文中保留的具体数字仅作为
带来源的实证出处，**不是可移植参数**。**核心框架不改动即可接入新场景**，只需新增一个场景目录。

| 层 | 位置 | 内容 |
|---|---|---|
| 通用核心 | [`core/`](core/)（`pdd.py` + `pdd_core/` + `schema/scenario.schema.json`） | 配置校验、占位符解析、引擎输入构造、结果解析、S0.0 阈值推导、打标、几何硬门、候选池、报告 |
| 场景配置 | [`scenarios/<id>/scenario.yaml`](scenarios/) | 该场景的全部差异化配置（唯一来源） |
| 场景文档 | `scenarios/<id>/README.md` + `playbook.md` | 使用说明、配置示例、命令级手册、实证来源、局限 |
| 场景逻辑 | `scenarios/<id>/metrics.py`（经 `plugins.metrics_module` 挂载） | 核心不覆盖的场景特定指标 |
| 场景声明 | `scenario.yaml` 的 `extras` | 核心不执行但必须显式承载的专有阶段/赛规/交付要求 |

**已接入场景**：`mc4r-vnar`（de novo + 三元 + 几何门 + 候选池）、`glp1r-vhh`（双引擎 + 多链对照 +
随机 seed）、`tnfr1-vhh`（亲和力成熟映射到同一级联）。索引与接入五步见
[scenarios/README.md](scenarios/README.md)。

**常用命令**（`CORE=core`）：
`validate` → `build-controls` →（跑引擎）→ `calibrate` →（`--update-gates` 写回并同步 scenario.yaml = 接受）
→ `schedule` →（跑引擎）→ `cache --requests requests.jsonl` → `schedule --cache`（补种子）→
`label --requests evaluation.jsonl`；生成侧 `pool` →（跑引擎）→ `geometry --requests evaluation.jsonl`；`selftest` 做核心自检（11 组回归用例，含「核心源码无
场景 token」的 lint；GitHub Actions 在 push/PR 跑同一入口）。运行依赖：Python ≥3.10 + pyyaml + numpy +
biopython；真实场景还需各案例 `sequences/`、MSA 与参照结构等外部资产（公开仓库不含，见 scenarios/README）。

**边界铁律**：不要把场景逻辑写回核心，也不要在核心里加 `if target == ...`；核心不认识的场景需求
走 `plugins.metrics_module`（需计算）或 `extras`（仅承载），二者都会被 `validate`/`show` 显式列出。

### 7.8 几何硬门（2026-12-07 用户同意：pair 分数只作必要条件）

**为什么**：多链 pair 分数/ipTM 是**必要条件**——已知真阳性 5/5 过门，但受体叠合后 binder
CA RMSD 中位 9.56 Å、链间最小重原子距中位 1.50 Å（5 seeds × 5 samples，有效 seed n=5）。**充分条件只能靠几何量**。

**判据**（全部由 `scenario.yaml` 的 `geometry` 段给出，核心不写死数值）：

| 判据 | 含义 | 备注 |
|---|---|---|
| `interpenetration_cutoff` | 链间最小重原子距 < 此值 = 物理不可能穿插 | **须按体系标定**：实测某三元协议 5 seeds × 5 samples 全部样本（含真阳性；有效 seed n=5）都 < 2.2 Å → 该判据在当前协议下无区分力，暂置 null 只报告 |
| `max_pocket_min_dist` | binder→口袋最小重原子距上限（超 = 漂离口袋） | 口袋定义在 `target.pocket`（注意编号口径） |
| `min_contacts` / `min_buried_sasa` | 接触残基数 / 界面埋藏面积下限 | 需实验锚定；无锚点前留 null |
| `epitope_jaccard_min` / `epitope_core_coverage_min` | 预测接触集 vs 设计表位集 | 无静态表位集时由 S1 双轴 site/pose 指纹承担 |
| `max_binder_rmsd_vs_ref` | 受体叠合后 binder CA RMSD 上限 | **只对同序列对照有意义** → `reference.applies_to: [control]` |
| `min_contact_recall` | 实验接触复现率 = \|预测∩参照\|/\|参照\| | 同上；参照接触集按同一截断从参照结构算 |
| 骨架二硫（`scaffold.qc.cys_pair_check`） | SG–SG ≤ 2.5 Å 成键；游离 Cys 判不过 | 残基号由结构判定，不写死 |

**实现约束**：残基配对按**序列比对**（构建体与实验结构编号体系常不同，嵌合构建体在不同区段偏移
不同 → 按残基号配对会静默配错）；叠合与 SASA 一律用官方实现（`Bio.PDB.Superimposer` /
`ShrakeRupley`），不手写 Kabsch；记录角色按候选名是否命中 `calibration.controls` 自动判定。
**每批随跑 1–2 个已知非结合者**作阴性对照；AF3 维持保险丝（§7.5）不日常使用。



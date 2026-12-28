# 场景注册表（scenarios/）

本目录是**场景特定配置与业务逻辑的唯一存放处**。核心（`../core/`）不含任何靶点、序列、阈值、
路径或引擎参数；新场景接入**只需在本目录新增一个子目录**，核心代码一行不改。

## 目录约定

```text
scenarios/<id>/
├── scenario.yaml     必需。唯一配置来源，字段契约见 ../core/schema/scenario.schema.json
├── README.md         必需。使用说明 + 配置示例 + 实证来源 + 局限
├── playbook.md       可选。场景专属实战手册（命令级）
├── sequences/        可选。靶点构建体 / 伙伴链 / 对照序列（FASTA）
├── metrics.py        可选。场景特定业务逻辑（核心通过 plugins.metrics_module 挂载）
└── <其他>            场景自己的配置副本（如生成引擎 yaml 的指针）
```

约束：
- `scenario.yaml` 的 `id` 必须等于目录名（核心校验）。
- 路径写 `<PLACEHOLDER>`（如 `<WORKSPACE_ROOT>/...`），运行时用 `--set NAME=VALUE` 或环境变量
  `PDD_NAME` 解析；未提供时核心**报错**，不静默猜路径。
- 场景文档里的每个数值都要能追到 `docs.evidence` 或项目 handoff。

> **公开仓库范围**：`.gitignore` 排除了 `scenarios/*/sequences/`，因此干净克隆**不含**三个真实案例的
> 靶点/伙伴/对照序列。`validate` 会报序列文件缺失，按各场景 README 自行放置后即可通过；
> 本地"完整案例验证通过"与"公开仓库内容"是两件事，不要混同。

## 已接入场景

| id | 靶点 / 骨架 | 类型 | 说明 |
|---|---|---|---|
| `mc4r-vnar` | MC4R × VNAR | de novo binder + Gs 三元效价 | RFD4 beam search 生成路线之一；S0.0 已校准；几何硬门已接 |
| `mc4r-vhh` | MC4R × VHH | de novo 激动剂 binder 全级联（S0.5 → S1 双轴 → S3 三元 → S3.5 消融 → S4 能量 → P6/P7） | 首个跑通 P6/P7 的场景（2026-12）：9 候选出组、6 核心进湿实验；**S1 双引擎同向守卫的来源事故**（旧 tier 只检主引擎，OD 象限 C 漏进 P6）→ `od_pool_floor` + `require_od_quadrant_a` + `pdd s1-concordance`；教训表见该场景 README §5b |
| `glp1r-vhh` | GLP-1R × VHH | de novo binder（专利 VHH 家族） | S0.0 已做（Mol-1 5 seeds）；超长 CDR3 分段审；OD 判别力倒挂 → 降级 |
| `tnfr1-vhh` | TNFR1 × VHH | 亲和力成熟（多引擎文库 + 级联） | 映射到同一 S0–S4 级联词汇；专有阶段（FR 溯源/热点扫描/赛规）放 `extras` |

## 接入新场景（五步）

1. **复制模板**：`cp -r _template <新id>`，把 `scenario.yaml` 里的 `id` 改成目录名。
2. **填必填段**：`scaffold` / `target` / `assemblies` / `engines` / `protocols`（`samples` 固定为 1） /
   `calibration` / `gates` / `docs`（schema 的 `required` 会逐项报错）。
3. **校验**：
   ```bash
   python3 ../core/pdd.py validate --scenario <新id> --set WORKSPACE_ROOT=<你的工作区>
   ```
   schema 错误与语义错误（引用不存在的引擎/体系、序列长度不符、MSA 记录数不符、
   id 与目录不符、靶点 MSA query 与序列不符…）会一次列全。
4. **产出与校准**：
   ```bash
   python3 ../core/pdd.py build-controls --scenario <新id> --out <面板目录> --set WORKSPACE_ROOT=...
   # 跑引擎后
   python3 ../core/pdd.py calibrate     --scenario <新id> --out <面板目录> --set WORKSPACE_ROOT=...
   python3 ../core/pdd.py calibrate ... --update-gates   # 写回 source=s00 的门（内存）→ 同步到 scenario.yaml 才算接受
   python3 ../core/pdd.py label --scenario <新id> --thresholds <面板目录>/s00_thresholds.json \
           --results '<结果 glob>' --requests <计划目录>/evaluation.jsonl --set WORKSPACE_ROOT=...
   # evaluation.jsonl = 已复用的历史作业 + 新提交作业（补种子轮用它打标，不会漏算复用的 seed）
   ```
   `calibrate` 产出的表带 `status`（ready/provisional）与 `accepted`：缺对照或分离度未通过 → provisional，
   调度与打标都会拒绝；ready 但未接受的表只能 `label --allow-unaccepted` 做探索性标注。
5. **写 README.md**：使用说明、配置示例、每个数值的实证来源、局限（`docs.limitations`）。
   首页用一张状态表写清每个环节是「已完成 / 已做但有结论 / 待校准 / 待实验」——
   结构预测只支持组装与姿态判断，功能结论由对应实验读数支持。

## 核心与场景的边界

| 属于核心（通用，不改） | 属于场景（配置/模块） |
|---|---|
| schema 校验、占位符解析、路径归一 | 靶点/骨架/序列/MSA/模板/口袋/表位 |
| 引擎输入构造（三种 dialect、任意链数） | 用哪些引擎、各自 dialect 与读数键名 |
| 结果解析（布局正则、读数键名适配） | 输出目录布局、seed 根、seeds×samples 协议 |
| 提交前序列去重、完整输入缓存、近门/晋级补种子 | 首轮种子数、同协议近门带宽、晋级门与目标种子数 |
| 阈值表元数据核验（场景/引擎/协议口径、ready/provisional、接受状态） | 正式门值本身（`gates.*`，source=s00/manual）与是否接受派生表 |
| 作业名携带输入指纹短标识；一份结果只登记给一个输入指纹 | 候选 id 命名规则 |
| 候选×输入版本归并（`label`/`geometry --requests`：按 base_fingerprint 分组，首轮+补跑合并，不同输入版本分别输出；清单即预期 seed 集合，部分完成 → PENDING）；评估清单 `evaluation.jsonl`（已复用 + 新提交）与历史复用结果自动纳入（清单按 引擎/协议/作业名/seed 四元组索引，同名多 seed 历史作业可评估；只认清单登记过的 `result_path`，未登记文件计入 `n_unregistered` 并忽略）；结构按完整样本编号匹配 | 各判据对候选的解读；首轮单 seed 分诊的解读 |
| ipSAE 读数（官方 ipsae.py 原样副本）：`label` 第二轴「任一轴越线即降级」、`geometry` 结构级判据、只报告模式；缺 PAE 不静默放行，不拿别的样本的 PAE 顶替；门线按引擎 × 体系 × 口径绑定（阈值表不带 ipSAE 线），调度只认 ipTM 轴；覆盖下限 min_seed_coverage；历史复用连同 PAE / 结构核验 | 是否启用第二轴与门线（**按引擎 × 体系 × 口径各自标定**，`calibrate` 不派生）、variant 口径（max / asym / min；min 先作双向分歧复核列）、覆盖下限、是否只报告 |
| 几何三态判定（PASS / FAIL / INCOMPLETE）；缺必需读数不静默放行 | 启用哪些判据、参照结构与 applies_to |
| MSA 封装（Mol-1/OD 路径字段；AF3 v1 内联正文 / v2 路径）与按正文计算的缓存身份 | 引擎版本与 `msa_delivery` |
| S0.0 阈值推导规则（分位带、同型铁律、分离度校验） | 对照序列与身份证据、背景层 glob、定锚区间覆盖 |
| 几何硬门算法（接触/埋藏面积/表位一致性/漂移/穿插/叠合 RMSD/二硫键） | 各判据的数值、参照结构与适用角色 |
| 候选池算法（谱系去重、检查点并集） | id 正则、检查点、幸存数、分支数、去重口径 |
| 报告渲染 | 报告里的场景叙述、局限、证据 |

**扩展点**：核心不认识的场景业务逻辑有两条合法出路——
① `plugins.metrics_module`（需要计算的指标，核心会把 `ctx` 传给场景模块）；
② `extras`（核心不执行、只做文档与报告承载的声明，例如赛规口径、专有阶段、交付要求）。
不要把场景逻辑写回核心，也不要在核心里加 `if target == ...`。

## 常用命令

```bash
CORE=<本 skill>/core
python3 $CORE/pdd.py validate --scenario <id> --set WORKSPACE_ROOT=...   # 校验
python3 $CORE/pdd.py show     --scenario <id> --set WORKSPACE_ROOT=...   # 摘要（--json 全文）
python3 $CORE/pdd.py selftest                                            # 核心自检
```

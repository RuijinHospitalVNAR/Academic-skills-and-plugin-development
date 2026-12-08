# core — 通用核心（场景无关）

本目录实现「场景配置 → 产物」的通用逻辑。**核心不含任何场景特定值**：靶点、序列、MSA、模板、
阈值、路径、引擎参数、判据数值全部来自 `../scenarios/<id>/scenario.yaml`。

- 新场景接入 = 新增一个 `scenarios/<id>/` 目录，**核心代码不改**。
- 核心自检：`python3 pdd.py selftest`（含「核心源码无场景 token」的 lint）。

## 目录

```text
core/
├── pdd.py                     启动器（无需安装/无需 PYTHONPATH）
├── schema/scenario.schema.json  场景配置契约（唯一真相源）
└── pdd_core/
    ├── schema.py              JSON Schema draft-07 子集校验器（零依赖）
    ├── paths.py               <PLACEHOLDER> 解析（--set / 环境变量 PDD_NAME）
    ├── seqio.py               FASTA / A3M 读写与一致性校验
    ├── scenario.py            场景加载 + 跨字段语义校验 + 访问器
    ├── engine_inputs.py       引擎输入构造（mol / opendde / alphafold3；任意链数；内容稳定 MSA）
    ├── identity.py            完整输入指纹 + 已核验结果缓存
    ├── scheduling.py          提交前去重、结果复用、近门/晋级按需补种子
    ├── results.py             结果解析（输出布局正则 + 读数键名适配 + 样本口径）
    ├── calibration.py         S0.0 阈值推导（分位带 / 同型铁律 / 分离度 / 重复测量处理）
    ├── labeling.py            用阈值表打标签（DROP / REVIEW / PASS + S1 双门）
    ├── geometry.py            几何硬门（接触 / 埋藏面积 / 表位一致性 / 漂移 / 穿插 / 叠合 RMSD / 二硫键）
    ├── pool.py                生成结果候选池（谱系去重、检查点并集）
    ├── report.py              markdown 报告
    ├── plugins.py             场景特定模块加载（metrics_module）
    ├── selftest.py            自检
    └── cli.py                 命令行
```

## CLI

```bash
CORE=<skill>/core
S=../scenarios/<id>
python3 $CORE/pdd.py validate       --scenario $S [--set NAME=VALUE ...]
python3 $CORE/pdd.py show           --scenario $S [--json]
python3 $CORE/pdd.py build-controls --scenario $S --out <面板目录> [--engine primary] [--assembly binary] [--protocol s05] [--dry-run]
python3 $CORE/pdd.py schedule      --scenario $S --protocol s05 --candidates <FASTA|CSV> --out DIR
                                    [--cache cache.jsonl ...] [--thresholds 同场景阈值.json]
python3 $CORE/pdd.py cache         --scenario $S --protocol s05 --results '<glob>' --out DIR
                                    (--requests requests.jsonl | --inputs-glob '<输入 glob>')
python3 $CORE/pdd.py calibrate      --scenario $S --out <面板目录> [--engine primary] [--protocol s05]
                                    [--controls-root DIR] [--min-seeds N] [--update-gates]
python3 $CORE/pdd.py label          --scenario $S --thresholds <阈值表.json> --results '<glob>' [--engine primary] [--csv out.csv]
python3 $CORE/pdd.py geometry       --scenario $S --root <引擎输出根> [--engine primary] [--assembly binary|ternary]
                                    [--protocol s05] [--seeds 1,2,3] [--role control|candidate] [--all-samples] [--out DIR]
python3 $CORE/pdd.py pool           --scenario $S --gen-dir <生成输出> --out <池目录> [--protocol s1] [--engines primary,orthogonal]
python3 $CORE/pdd.py selftest
```

典型顺序：`validate` → `build-controls` →（跑引擎）→ `calibrate` → `label`；
生成侧：`pool` →（跑引擎）→ `geometry`。

退出码：`calibrate` 在对照 seed 数不足时返回 2（阈值表视为未完成锚定）；`validate`/`build-controls`
校验失败返回 1。

## 提交前去重、结果复用与按需补种子

> 单个案例不能证明不同种子数的效率差异。场景可选择“首轮少量 seeds、近门/晋级补足”，
> 目的是降低大规模初筛的初始算力；这是调度选择，不等于已证明效率更高或统计等价。

```bash
# 1) 首轮：相同序列只保留一个代表，按 scheduling.initial_seeds 生成输入（当前案例为1）；不启动引擎
python3 pdd.py schedule --scenario ../scenarios/<id> --protocol s05 \
  --candidates <id,sequence CSV 或 FASTA> --out <计划目录> --set NAME=...

# 2) 本轮完成后：从 requests.jsonl 重算输入指纹，并与同名同 seed 的结果配对
python3 pdd.py cache --scenario ../scenarios/<id> --protocol s05 --engine primary \
  --requests <计划目录>/requests.jsonl --results '<结果 glob>' --out <缓存目录> --set NAME=...

# 3) 再次计划：已运行 seed 不重交；已配置规则的案例按阈值只补近门/晋级候选的缺失 seed
python3 pdd.py schedule --scenario ../scenarios/<id> --protocol s05 \
  --candidates <候选文件> --out <下一轮目录> --cache <缓存目录>/cache.jsonl \
  --thresholds <同场景阈值.json> --set NAME=...
```

`cache` 也接受 `--inputs-glob`（与 `--requests` 二选一）登记历史作业，但必须有原始输入 JSON。
只有 job 名与 seed 配对且结果含有效 ipTM 才登记；缺结果写入 `missing`，没有可登记项返回 2。
MSA 以**文件内容 SHA256**标识，目录形式的历史 MSA 不支持自动登记；不要猜目录内文件。

`scheduling.protocols.<协议>` 支持：

| 字段 | 规则 |
|---|---|
| `initial_seeds` | 首轮种子数，默认协议全部 seeds；由各场景显式配置 |
| `near_gate/near_margin/near_gate_seeds` | 缓存中位数满足 `abs(median-gate)<=margin` 时补至指定数 |
| `promotion_gate/promotion_seeds` | 缓存中位数 `>=gate` 时补至指定数；与近门同时命中取较大目标 |
| `seed_list` | 协议种子的固定、有序集合；`seeds_mode=any` 必须显式提供 |

- 指纹包含场景、引擎/版本/执行选项、协议/samples/assembly、完整链序列与 MSA 内容及 seed；
  job 名称不影响身份。任一科学输入改变即不复用；历史重复读数会保留并合并，但同 seed 不再提交。
- 补种子只沿原协议 seed 列表顺序补齐，不发明新 seed，不自动修改门值或淘汰候选。
  哪些场景启用近门或晋级规则完全以各场景 `scheduling.protocols` 为准，核心不保存案例差异。
- `decisions.csv` 区分 `duplicate_sequence`、`near_gate_topup`、`promotion_topup`、`reuse_complete`；
  `n_cached` 是协议种子范围内全部核验读数，`n_reused` 是计入当前目标 seed 的读数，`extra_cached_seeds` 也参与中位数。
- 不写 `--thresholds` 就只按初始种子数执行；提供后，已配置但缺失的门值会报错，不静默放行。
- 单个案例不足以比较不同种子数的效率；少种子初筛若被场景启用，只是算力调度选择，不代表统计等价。
  后续仍应积累跨案例漏放率与节省率；缓存核验不替代该验证，也不等于引擎输出兼容。

## 关键设计约定

1. **统计单位 = seed**；`sample` 是伪重复。结果解析默认只取 `sample 0`（与「seeds × sample 1」
   协议一致）；几何门用 `--all-samples` 收全部样本。
2. **顶层类型跟随引擎**：`engines.*.top_level`（list/dict）必须与该引擎历史可用输入一致——
   写错会在引擎的预处理阶段才报错，白等很久；`build-controls` 会做落盘校验。
3. **残基配对按序列比对**（`geometry.align_pairs`，官方 `PairwiseAligner`）：设计构建体与实验
   结构的编号体系常常不同（且嵌合构建体在不同区段偏移不同），按残基号配对会静默配错。
4. **叠合与 SASA 一律用官方实现**（`Bio.PDB.Superimposer` / `ShrakeRupley`），不手写 Kabsch。
5. **重复测量**：`calibration.background.duplicate_policy` 默认 `pool_seeds`——同一 binder 序列在
   多个 job/层重复出现时合并全部读数后取中位（顺序无关）。`keep_first` 是旧口径，顺序相关且丢弃
   测量信息，仅为复现历史数字保留。
6. **参照类判据有角色**：`geometry.reference.applies_to` 限定 `binder_rmsd_vs_ref` /
   `contact_recall` 只对哪些角色生效（默认 `["control","candidate"]`；同序列对照验证通常设
   `["control"]`）。记录角色默认按候选名是否命中 `calibration.controls` 自动判定。
7. **不静默放行**：占位符未解析、MSA query 与序列不符、MSA 记录数与声明不符、id 与目录不符、
   协议引用不存在的引擎/体系、靶点序列长度与声明不符——全部报错。

## 语义校验清单（schema 之外）

| 检查 | 说明 |
|---|---|
| `id` == 目录名 | 避免场景注册表歧义 |
| 靶点序列可解析且长度与 `construct.length` 一致 | 防陈旧配置 |
| 体系链 id 唯一；`source=design` 只能用于 `role=binder` | 防错链 |
| 协议引用的引擎/体系必须已声明 | 防悬空引用 |
| 阳性对照缺失 | 报错（schema 允许无阳性，但 §7.6 要求注记降级路径） |
| `dedup_by=binder_sequence` 需要 `inputs_glob` | 去重需要序列来源 |
| `gates.*.source=s00` 但背景为空 | 矛盾 |
| `geometry.reference.structure` 存在 | 防悬空参照 |
| `scaffold.qc.cys_pair_check=true` 至少给一条判据 | 防空判据 |
| `refinement.position=end` | 与定稿冲突（放在全部筛选之后会失去验证基准） |
| `results.layout=custom` 必须给 `path_regex` | 防解析不到结果 |
| 靶点 MSA query == 靶点序列；记录数 == `msa.n_seqs` | 防错配 MSA 静默产出错误读数 |

## 扩展点（核心不改）

| 需求 | 做法 |
|---|---|
| 新靶点/骨架/引擎/协议 | 只改 `scenario.yaml` |
| 新链数体系（三元/四元/…） | `assemblies` 增加条目（链 id/角色/来源） |
| 新输出布局 | `engines.*.results.layout=custom` + `path_regex`（含 job/seed/sample 命名组） |
| 新读数键名 | `engines.*.results.metric_keys` |
| 新指标（骨架/家族特定） | `plugins.metrics_module`（场景自己的 python 模块，`register(registry)` 或 `METRICS`） |
| 核心不执行的场景声明 | `extras`（只做文档与报告承载） |
| 额外协议 | `protocols.extra.<名字>` |

## 差分验证（与项目既有脚本对拍）

核心不是重写一遍就算数——每条与既有实现重叠的逻辑都在真实数据上对拍过：

| 逻辑 | 对拍对象 | 结果 |
|---|---|---|
| S0.0 阈值推导 | 既有 `s00_calibrate.py`（真实结果） | `duplicate_policy=keep_first` + `dedup_scope=stratum` 下，背景 n、各层 n 与中位、合并中位、seed SD、三个对照中位**逐值一致**；四个门差 0.001–0.002，根因是层内重复序列的保留顺序（既有脚本用 glob 顺序、核心用排序顺序）——即旧口径本身顺序相关 |
| 候选池 | 既有 `build_final_pool.py`（真实生成输出） | `require_early_rollout=true` + `dedup_by=none` 下 **74/74 条逐行一致**（id/来源/源 id/序列/reward/谱系）；默认口径（方案 A 字面定义）多 1 条「只在终点出现的幸存谱系」 |
| 几何 | 手工核对过的三元输出 | 受体叠合 RMSD、binder CA RMSD、接触数、链间最小距与手工计算一致；并据此更正了一处历史口径（见场景 README） |

## 已知限制

- 引擎**跨运行不可复现**（同一输入+同一 seed 在不同 job 读数不同）——这不是核心缺陷，但阈值
  不确定度必须计入；`calibrate` 会输出 `between_run_sd_median` 供场景注记。
- 接触计算是 O(残基 × 原子) 的精确实现，未做空间索引；大体系批量会慢（可接受，勿为此改算法）。
- `buried_sasa` 依赖 `Bio.PDB.SASA`；缺失时该指标为 `None` 并跳过判据。
- 核心不调度 GPU、不跑引擎：它只生成输入、解析结果、计算判据。运行器由各场景自己的脚本负责。

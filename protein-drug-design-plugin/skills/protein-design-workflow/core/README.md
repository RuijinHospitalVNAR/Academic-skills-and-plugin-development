# core — 通用核心（场景无关）

本目录实现「场景配置 → 产物」的通用逻辑。**核心不含任何场景特定值**：靶点、序列、MSA、模板、
阈值、路径、引擎参数、判据数值全部来自 `../scenarios/<id>/scenario.yaml`。

- 新场景接入 = 新增一个 `scenarios/<id>/` 目录，**核心代码不改**。
- 运行依赖：Python ≥3.10 + `pyyaml`（配置）+ `numpy`（分位数）+ `biopython`（几何，按需导入）。
  schema 校验器零依赖；`selftest` 只用合成场景 + 仓库自带的场景配置文件（不读序列/MSA/结构），不需要任何外部资产。
- 核心自检：`python3 pdd.py selftest`（11 组：schema / 非法配置拒绝 / 无场景 token / 端到端 / 占位符 /
  调度与缓存归属与候选×输入版本打标 / 双引擎登记 / 评估清单（历史复用不漏算）/ AF3 MSA 封装 / 几何判定 / ipSAE / S1 双引擎同向）。
  GitHub Actions 在 push/PR 时跑同一入口。

## 目录

```text
core/
├── pdd.py                     启动器（无需安装/无需 PYTHONPATH）
├── schema/scenario.schema.json  场景配置契约（唯一真相源）
└── pdd_core/
    ├── schema.py              JSON Schema draft-07 子集校验器（零依赖）
    ├── paths.py               <PLACEHOLDER> 解析（--set / 环境变量 PDD_NAME）
    ├── seqio.py               FASTA / A3M 读写与一致性校验
    ├── scenario.py            场景加载 + 跨字段语义校验 + 访问器（含 control_seeds）
    ├── engine_inputs.py       引擎输入构造（mol / opendde / alphafold3；任意链数；MSA 内联或路径）
    ├── identity.py            完整输入指纹（MSA 按正文哈希）+ 已核验结果缓存 + 归属核验
    ├── scheduling.py          提交前去重、结果复用、近门/晋级按需补种子（门值来自场景 gates 或已接受阈值表）
    ├── results.py             结果解析（输出布局正则 + 读数键名适配 + 样本口径）
    ├── calibration.py         S0.0 阈值推导 + 阈值表元数据核验（status / accepted）
    ├── labeling.py            按候选归并打标签（DROP / REVIEW / PASS / INCOMPLETE + S1 单引擎三列）
    ├── concordance.py         S1 双引擎同向判定（v0.9.35）：跨引擎 join → engines_concordant / tier + 回归守卫
    ├── liabilities.py         序列 liabilities 预扫（v0.10.2）：糖基化 / Cys 数硬剔除 + 脱酰胺等注记（WT 相对 / 全序列）
    ├── wetlab.py              湿实验基因合成打包（v0.10.2）：最频密码子 + 位点避让（双链 / 双密码子）+ QC + 清单
    ├── geometry.py            几何硬门判定（PASS / FAIL / PENDING / INCOMPLETE）
    ├── pool.py                生成结果候选池（谱系去重、检查点并集）
    ├── report.py              markdown 报告
    ├── plugins.py             场景特定模块加载（metrics_module）
    ├── selftest.py            自检（回归用例）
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
                                    [--cache cache.jsonl ...] [--thresholds 同场景已接受的阈值.json]
python3 $CORE/pdd.py cache         --scenario $S --protocol s05 --results '<glob>' --out DIR
                                    (--requests requests.jsonl | --inputs-glob '<输入 glob>')
python3 $CORE/pdd.py calibrate      --scenario $S --out <面板目录> [--engine primary] [--protocol s05]
                                    [--controls-root DIR] [--min-seeds N] [--update-gates]
python3 $CORE/pdd.py label          --scenario $S --thresholds <阈值表.json> --results '<glob>' [--engine primary]
                                    [--requests evaluation.jsonl ...] [--protocol s05] [--allow-unaccepted] [--csv out.csv]
python3 $CORE/pdd.py geometry       --scenario $S --root <引擎输出根> [--engine primary] [--assembly binary|ternary]
                                    [--protocol s05] [--seeds 1,2,3] [--requests evaluation.jsonl ...]
                                    [--role control|candidate] [--all-samples] [--out DIR]
python3 $CORE/pdd.py pool           --scenario $S --gen-dir <生成输出> --out <池目录> [--protocol s1] [--engines primary,orthogonal]
python3 $CORE/pdd.py s1-concordance --scenario $S --primary-csv <主引擎 label.csv> --orthogonal-csv <正交引擎 label.csv> \
                                    [--dualaxis-csv <官方双轴 per-design.csv>] [--csv <输出>] [--no-guard]
python3 $CORE/pdd.py liabilities    --scenario $S --candidates <FASTA|CSV> --out DIR [--reference none|wt] [--wt SEQ]
python3 $CORE/pdd.py wetlab-pkg     --scenario $S --candidates <FASTA|CSV> --out DIR [--sitefree] [--sites EcoRI,KpnI,...]
                                    [--codon-table <amino_acid,codon CSV>] [--core-column COL --core-value 1]
python3 $CORE/pdd.py selftest
```

典型顺序：`validate` → `build-controls` →（跑引擎）→ `calibrate` →（`--update-gates` 并同步到
scenario.yaml = 接受）→ `schedule` →（跑引擎）→ `cache` → `schedule --cache`（补种子）→ `label --requests`；
生成侧：`pool` →（跑引擎）→ `geometry --requests`。

退出码：`calibrate` 在对照 seed 数不足时返回 2（阈值表 `status=provisional`）；`cache` 没有可登记项返回 2；
`label` 整批没有可打标的结果返回 1（`--csv` 只写表头，旧文件被覆盖）；`geometry` 没有可用记录返回 1
（空表覆盖旧报告）；`validate`/`build-controls`/`label` 校验失败返回 1；`liabilities` / `wetlab-pkg` 的输出目录已存在、
候选表缺列或 id 重复、`--sites` 未知酶名、`--codon-table` 非法 → 退出 1 并说明原因。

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

# 3) 再次计划：已运行 seed 不重交；按场景配置的规则只补近门/晋级候选的缺失 seed
python3 pdd.py schedule --scenario ../scenarios/<id> --protocol s05 \
  --candidates <候选文件> --out <下一轮目录> --cache <缓存目录>/cache.jsonl --set NAME=...
```

**两份清单，各司其职**（每次 `schedule` 都产出）：

| 文件 | 内容 | 用途 |
|---|---|---|
| `requests.jsonl` | **仅新提交作业**（带 `input`） | 运行端派单；`cache --requests` 登记 |
| `evaluation.jsonl` | **已复用的历史作业 + 新提交作业**（`reused: true/false`，复用行带 `result_path` / `result_sha256`） | `label` / `geometry` 的完整预期结果集合 |

打标/几何**必须传 `evaluation.jsonl`**：调度目标是 5 个 seed、复用 1 个、提交 4 个时，只拿提交清单打标会把
复用的那个 seed 漏掉（4/4）。`label` / `geometry` 会按评估清单里复用行的 `result_path` **自动把历史结果纳入
读取**——历史目录不在本轮 `--results` / `--root` 范围内也不漏算；内容与登记缓存时的 sha 不一致则拒绝
（与 `load_cache` 同口径），文件已不在则该 seed 按缺结果处理。评估清单里的复用作业没有 `input`，`cache --requests`
不接受它。全部命中缓存时 `requests.jsonl` 为空而 `evaluation.jsonl` 仍是完整的。

**清单索引是四元组（引擎 / 协议 / 作业名 / seed）**：经 `cache --inputs-glob` 登记的历史作业常常**一个作业名
下有多个 seed**（如一份输入 JSON 的 `modelSeeds` 含 100 个 seed），其指纹逐 seed 不同——这是合法的，`label` /
`geometry` 按 seed 逐条认领。只有**同一四元组**对应不同输入指纹才拒绝整份清单（`请求清单中作业 …（seed …）
对应多个输入指纹`）。**历史复用只认登记过的文件**：复用作业的结果只从 `evaluation.jsonl` 复用行的
`result_path` 读取；`--results` / `--root` 范围里即使出现同名同 seed 的文件，只要不是清单登记过的路径，
就计入 `n_unregistered` 并忽略（不会顶替、也不会把读数混进标签）。已登记的文件缺失时沿用缺跑判定
（多 seed 排期 → PENDING 并列 `missing_seeds`）。**CIF 按完整样本编号匹配**：从文件名
`_sample_<N>.cif` 提取整个编号转整数比较，sample 1 不会拿到 sample 10 的结构；summary 不带编号而目录里
只有带编号的 CIF 时不猜（结构置空，该样本 INCOMPLETE）。

**PAE 政策（ipSAE 的原料保障）**：引擎可声明 `pae_required_min_seeds`（如 Mol-1 的 5）与 `pae_run_flag`（如
`--need_atom_confidence true`）——本引擎的协议 seed 数达到阈值时：① `schedule` 在 `requests.jsonl` 每行标注
`pae_required: true` + `pae_run_flag`，并在摘要里提示运行端；`build-controls` 对 ≥阈值的对照同样标注；②
`cache --requests` 登记前核验每份结果都有**可用的** full_data PAE（`results.full_data_path` 定位不猜；内容核验
`pae` / `token_pair_pae` 为非空、行列一致且**每个元素都是有限数值**的方阵——`{}`、损坏 JSON、非方阵、内部字符串 /
NaN 在登记时即拒绝，不再到打标才发现），缺 PAE **拒绝登记**并提示带开关重跑（已有结果无法事后补算）；
`--inputs-glob` 模式（历史结果）只计数告警、不拒绝。核心不启动引擎，开关本身由运行端执行；筛选端的双保险是
label 的「缺 PAE 不静默放行」（见上文 ipSAE 一节）。**schedule 的提示**：复用 seed 全部来自旧格式缓存（登记时
无 PAE）且该引擎 × 体系启用了 ipSAE 门时，plan 摘要输出 `ipsae_rerun_hint`（decisions.csv 的 `ipsae_rerun_seeds`
列给出逐候选清单）——有原始 PAE 的重新 cache 登记，确实缺 PAE 的 seed 须带开关补跑。

**门值来源**：不给 `--thresholds` 时直接读场景 `gates.s05/s1` 里 `source=s00|manual` 的正式门；显式
`--thresholds` 优先。两者都没有而场景又配了近门/晋级规则 → 报错，不静默不补。

**作业名**：`<候选>--<协议>--<引擎>--seed<seed>--<输入指纹前8位>`。候选 id 相同但输入改变时作业名不同，
旧结果不会被归到新输入。

**缓存归属**：一份结果文件只能登记给一个输入指纹；同名同 seed 的输入只能对应一个输入；`--requests`
登记时重算指纹并与计划时记录对账，计划后改动输入直接拒绝。**结果路径一律规范化为绝对路径**（登记时写
绝对路径、加载时先 `abspath` 再比对）——同一结果以相对/绝对两种形式登记不会绕过跨缓存冲突检查。
**双引擎共用一份计划**（如 `s1` 同时声明 Mol-1 与 OpenDDE）分别登记时，登记器只处理清单中**本次引擎与
协议**的行，并用该作业自己的引擎重算指纹；清单里没有该引擎/协议的作业会明确报错。`cache` 也接受
`--inputs-glob`（与 `--requests` 二选一）登记历史作业，但必须有原始输入 JSON——该模式只按 job 名 + seed
配对、不核验计划指纹，**调用方必须保证输入就是当时实际运行的那份**；跨多次登记把同一旧结果绑给两个不同
输入，会在 `load_cache` 时被判为来源冲突并拒绝。只有 job 名与 seed 配对且结果含有限 ipTM 才登记；缺结果
写入 `missing`。

**旧缓存只读体检（v0.9.33 P2；v0.9.34 单趟扫描 + 分类；v0.9.35 先收集后校验、顺序无关）**：
`identity.audit_cache(paths, engines=None)` 逐条**只读**核对已登记的缓存行；`scheduling.plan` 把它与加载合并成
**一趟扫描**（`load_cache(paths, problems=…, engines=…)` 与 `audit_cache` 同源），每条问题记录为
`{cache, line, job_name, seed, result_path, result_sha256, fingerprint, base_fingerprint, kind, reason}`
（读不到也报告、不抛异常），`info["cache_audit"]` 保留**缓存文件名 / 行号 / 结果路径**，合并多个缓存时仍能定位来源。

**先按规范化路径收集全部来源，再逐条校验，最后才决定是否复用**（v0.9.35 P1）：修复前首条记录通过文件核对之前
就记下路径归属、同路径同指纹的后续行直接跳过，于是「哪个缓存在前」决定了哪些记录被复用、是否中止。相同文件的
实际哈希只算一次。**同路径所有有效登记的 summary 哈希先核对、配套文件问题后处理**（v0.9.36 P1-2）：同一次重跑
同时改写 summary 与配套文件时，必须整批中止的来源冲突不会被配套文件冲突降级成局部恢复；同一组汇总给出全部诊断，
按最高严重程度决定是否中止。同一 summary 的多条登记**相容**时，优先采用已通过核验且配套文件齐全的一条、
**只计一次**（选择与传入顺序、行顺序无关）；不同路径的独立重复测量照常保留。问题分两类：

| kind | 情形 | 处置 |
|---|---|---|
| `recoverable` | 结果文件缺失；行格式损坏（不是 JSON / 缺必需字段 / 字段类型非法 / `iptm` 非有限）；**登记的 summary 哈希缺失或格式非法**（空串 / null 不得跳过核验）；**缓存 iptm 与已核验的 summary 读数不一致**；作业名错配；**声明了配套文件路径就必须带有效哈希**（缺失 / 格式非法 / 内容不符 / full_data 无效；完全没登记配套文件的历史结果保留兼容）；登记的结构 / full_data **不是当前引擎布局会认领的那一份**；**登记的作业名 / seed 与布局解析不一致**（标 `untrusted_identity`，不得用于补跑归属）；同一路径的作业名 / seed 不一致；**同一 summary 的配套文件登记冲突**（同一种配套文件登记了不同的路径 / 哈希） | **只隔离这一条（或这一条路径）**——其余照常复用，该 seed 本轮按新提交处理（产生部分计划，不再整批中止）；冲突路径保留审计记录 |
| `fatal` | **同路径对应多个指纹**；**任一有效登记的 summary 哈希与现文件矛盾**；缓存文件读不到 | **整批中止**（加载器照旧抛错）——两种顺序都中止并报告来源文件与行号；「逐条隔离」不等于任何异常都不中止 |

升级场景下旧版本登记的坏记录（作业名错配、字符串 / 非有限 `atom_plddt`、v0.9.32 登记的无编号 `other.cif`）不再
占满本轮计划——修复前它们被当作「已完成」而新提交为 0，直到打标才 INCOMPLETE。**已登记哈希发生变化时尽早报告，
不自动接受变化后的内容**（原料哈希变化按 `recoverable` 隔离补跑，summary 内容变化按 `fatal` 中止）。类型异常
（`seed=null`、缺 `job_name`、`format_version=null`、`result_path=null`、`fingerprint=[]`）一律转成带文件名与
行号的诊断，不再让体检 / 调度抛 TypeError / KeyError。体检不修改缓存文件；要彻底清掉坏记录仍按正常流程重新
`cache` 登记。

**同路径缺哈希登记与身份未核实（v0.9.37 P2）**：同路径的多条登记中，配套文件哈希区分「缺键 / null / 空串 /
格式非法 / 有效」并格式化输出诊断（不再把字符串与 `None` 一起排序抛 `TypeError`），缺失哈希的文件不参与
评估，无关有效记录保留；同路径有效登记的 summary 哈希矛盾仍优先按 `fatal` 中止。登记身份核对与文件可用性
分开记录：缓存 `iptm` 不一致、配套文件异常等不再提前跳过布局核对，`engine_key` 缺失或未知时给出明确诊断并把
该记录按不可信隔离（不得用于补跑归属）；归属不明的异常路径写入补跑行的 `superseded` 供打标 / 几何排除，补跑
返回前无论只扫新目录还是扫共同父目录都保持 `PENDING`（验收回执 `n_new=1, n_ok=0`、退出 1；`--need` 只接受
summary / struct / ipsae 打包档位，不是任务数）。

**身份未经核验是默认状态（v0.9.38 P1）**：每条体检记录带正面核实标记 `identity_verified`——只有按当前引擎布局
重新解析、且登记的作业名与 seed 都与布局一致时为 True；调度器只凭它按 seed 精确归属。结构损坏 / 缺字段 /
类型异常（`pae_sha256=null`、`iptm` 存成字符串、`engine_key=[]`）与配套文件登记冲突等提前返回分支一律
`untrusted_identity=True`、`identity_verified=False`，按输入指纹隔离并把异常路径写进同 base 补跑行的
`superseded`——修复前这些分支不带标记，被按自报 seed 归属，真正要补的 seed 沿用旧作业名且无补跑标识，旧文件
在补跑前就能让扫共同父目录的打标 / 几何 / 验收全部通过。

**同一物理文件的坏副本不排除已核验记录（v0.9.38 P2-§2）**：同一文件既有已核验的完整登记又有结构损坏的副本
（如 `seed=null`）时，先对这条文件的所有来源作一次判定：完整登记的来源 / 布局 / 哈希均已核实，且坏副本没有
相矛盾的有效证据（指纹 / summary 哈希相同、缺失或**格式非法**）→ 只隔离坏副本（`duplicate_of_verified=True`），
文件照常复用、不进 `superseded`；坏副本的指纹 / summary 哈希**格式有效**（64 位十六进制）却与已核验登记不同
→ 来源冲突，按现有严重冲突规则中止（v0.9.39 P3-§6：截断串等格式非法值不算证据）。写计划前核对有效复用路径与
隔离路径的交集为空（不为空直接报错，不出计划）。

**按物理文件身份归并（v0.9.39 P1-§2）**：缓存归并、配套文件登记、复用路径索引、已隔离路径、打标与几何统一用
读取期间的物理身份 `identity.file_key`——存在且可 stat 时是 `(设备号, inode)`（`os.stat` 跟随软链接，软链接目录 /
硬链接文件与真实路径归为同一文件；只做 realpath 覆盖不了硬链接），否则退回规范化绝对路径（保留缺失诊断）。所有
原始路径仍留在登记与诊断里供定位；设备号与 inode 只在本次读取期间有意义，不作为跨机器的永久标识。修复前按
绝对路径字符串分组：同一结果经别名目录再登记一次就被当成独立读数计两次（10 份算成 15 份，中位数 0.475 → 0.90，
DROP → PASS）。真正独立的重复测量（不同文件、同值）照常保留（15 份）；同一物理文件的归属 / 配套登记矛盾明确报
冲突。**每批结果只从一个真实目录登记**，不要把软链接 / 硬链接副本再登记一遍。

**双指纹归属两道核对（v0.9.39 P1-§3）**：第一道——同一物理结果的全部来源之间，输入指纹与基础指纹
（`base_fingerprint`，输入版本）都必须一致，矛盾在择优前中止并打印来源行；第二道——调度把缓存用于本轮候选之前，
用**当前输入**逐 seed 重算预期 `fingerprint`（`identity.fingerprints_for_seeds`：输入只规范化一次，不按 seed 重复
读取 MSA 等大文件），只有一致的记录计入复用；登记指纹与重算不一致的记录（典型：`base_fingerprint` 被改成另一
候选的、而指纹 / 作业名 / 结果路径仍属于原候选）隔离进 `cache_audit`（带缓存文件与行号）并明确补跑。修复前
仅按基础指纹取历史结果，A 的一份结果会计入 B（B 由 PENDING 4/5 变 OK / PASS 5/5，且随缓存顺序翻转）。对来源
可疑的缓存请用原始提交清单重新登记，不要靠调整缓存顺序消除差异。

**复用输出目录拒绝清单外旧任务（v0.9.39 P2-§4）**：`--out` 已存在且作业目录里有不在本轮清单内的旧输入文件时，
`schedule` 直接拒绝并说明位置（本轮不写清单与输入；保留历史文件、不自动清空用户目录）——修复前覆盖清单后旧文件
仍留在目录（清单 0 份、目录 5 份），整目录同步到服务器会混入旧任务。请为每次计划使用新的 `--out`；同一目录、
同一份缓存重跑（作业名一致）不受影响。

**非字符串路径字段（v0.9.39 P2-§5）**：缓存行 `result_path` 为数字 / 数组 / 对象时按字段类型非法隔离，原值与
行号留在 `cache_audit`；只有非空合法路径才进入按路径排除的集合（`superseded` 条目不写坏值），补跑标识照常保留，
补齐后可正常评估。历史清单行 / `superseded` 条目里的坏路径给出带清单文件与行号的诊断（`load_request_map`），
不再在路径函数上抛异常堆栈；请用可信输入和结果重新生成有问题的缓存，再生成计划。

**补跑与被替代的旧文件可区分（v0.9.34 P1）**：被体检隔离的记录按 `(base_fingerprint, seed)` 归到补跑作业名下，
补跑作业名追加**运行标识** `--r<6 位标识>`（由「缓存文件 + 行号 + 结果路径 + 登记哈希」决定：缓存状态不变时重跑
`plan` 不改名），清单行同时带上 `superseded`（被隔离记录的作业名 / 结果路径 / 登记哈希 / 缓存文件与行号 / 原因）与
`resubmit_tag`。归属不到 `(base, seed)` 的隔离记录（行损坏 / 缺字段）无法排除它属于本轮某个补跑 seed——保守起见
本轮**全部新提交**都带运行标识。输入指纹不含作业名，补跑仍是同一输入。打标与几何**共用同一归属判断**
（`labeling.claim_scan_record`）：被隔离的旧路径先于一切认领被排除（`superseded`），旧作业名的文件也对不上新行——
补跑结果回来之前旧文件填不上空缺，同名旧文件与新文件并存时也不会未经确认就合并统计；**合法的多次独立复跑照常
保留**（同作业名同 seed 的多份未隔离结果按「同 seed 先取中位」合并）。`label` 的 `reason` 会注明「N 份已被体检
隔离的旧结果未纳入」。

**清单体系与输入身份冲突（v0.9.34 P1-2；v0.9.35 P1-2 身份歧义）**：`labeling.load_request_map(paths, scn=…)`
对每一行先核对体系——协议**声明了固定体系**时，清单只能省略（继承协议）或填同一个，显式填另一个已声明体系即报错
（带清单文件名与行号）；体系未在场景声明同样报错。同一 `(引擎, 协议, 作业名, seed)` 的多行再核对**体系、输入
指纹与身份**：

- 体系不同或指纹不同 → 拒绝（不再「主字段取第一行」）；
- **候选 ID 不同 → 拒绝**（v0.9.36 P1-1：同一条输入换用两个候选 ID 复用同一历史作业时，合并清单会让同一候选
  从 PASS 变成 DROP——预期 seed 数也会跟着缩水，仅看完整性标志发现不了；如需合并别名，须显式记录代表 ID 与
  别名，不得靠读到的第一行决定归属）；
- **指纹一条有一条无** → 拒绝（旧式缺指纹记录与新版混用，无法确认来源）；
- **同时出现「本轮新提交」与「历史复用」两种身份** → 拒绝（归属有歧义：新结果与登记路径无法区分）——
  修复前沿用首行的 `reused`，合并首轮与复用轮清单时标签随 `--requests` 顺序翻转（10 条读数 / 0.50 / REVIEW ↔
  5 条 / 0.90 / PASS）；提示改用覆盖本轮新提交与历史复用项的**最新完整 `evaluation.jsonl`**。不同协议、不同
  seed 与多条合法复用登记（指纹一致）的合并照常保留。

结果与行顺序、多份清单的传入顺序无关。`accept_check.py` 用同一口径（退出码 2 并列出冲突行），三个入口一致。
**明确被替代的旧作业整体从清单移除**（v0.9.35 P2-§3）：补跑行 `superseded` 点名的 `(引擎, 协议, 作业名, seed)`
不再计入预期集合、不再合成缺失记录、不再按登记路径读取——作业名精确匹配，同 seed 的合法独立复跑（另一个作业名）
不受影响。

**验收直接消费核心保留行（v0.9.38 P2-§3）**：多份清单合并（旧提交 + 补跑 + 同名独立复跑）时，`accept_check.py`
不再按四元组回选原始行，而是按来源文件 + 行号 + 复用身份回选 `load_request_map` 实际保留的每一行（各行的
`pae_required` / `pae_run_flag` 原样保留）——修复前独立复跑让原键继续存在，被替代的旧提交重新进入待回传集合
（1/2、退出 1）；现在五种合并顺序都只要求回传本轮补跑的 1 份。

**被替代关系按记录核对，不再按作业名整组移除**（v0.9.37 P1）：`superseded` 条目保存被替代记录的
`fingerprint` / `base_fingerprint`、原路径与登记哈希；`load_request_map` 逐条判断——不同输入的记录不可互相
替代（保留），同输入同 seed 不同有效路径的独立复跑只排除实际被点名的那条路径，带路径的历史复用行还核对规范化
路径与已登记哈希；没有路径的旧提交行只有在输入指纹、引擎、协议、作业名与 seed 都能核实时才移除，资料不足时
给出源行与冲突说明并拒绝含糊的合并。移除后重建分组、复核剩余冲突，并核对每个候选 × 输入版本 × 引擎 × 协议的
预期 seed 集合未被缩小（缺 seed 直接报错并提示重新 `schedule`）——修复前 A/B 共享历史作业名时 B 会从 5/5
缩成 3/3（0.10 → 0.90、DROP → PASS），5 个全重名时 B 整行消失。

**指纹规则（format_version=2）**：场景、引擎/版本/执行选项、协议/samples/assembly、完整链序列、MSA
**正文**哈希、seed。路径字段按文件内容哈希，内联字段按正文哈希——同一份 A3M 不论封装方式身份相同；
字段缺省（引擎自动生成 MSA）、空串（无外部 MSA）、有内容是三种不同身份。旧规则（v1）缓存行不匹配、
不报错、直接跳过。目录形式的历史 MSA 不支持自动登记；不要猜目录内文件。

**历史结果迁移（2026-12-09 更正）**：重新 `schedule` 会生成**带输入指纹的新作业名**，旧输出通常无法用
新清单直接登记。旧名结果要复用，应改用 `cache --inputs-glob` 指向**当时实际运行的原始输入 JSON**
（不是新计划生成的输入），并接受来源校验：同一结果不得再登记给其他输入。

`scheduling.protocols.<协议>` 支持：

| 字段 | 规则 |
|---|---|
| `initial_seeds` | 首轮种子数，默认协议全部 seeds；由各场景显式配置 |
| `near_gate/near_margin/near_gate_seeds` | 缓存中位数满足 `abs(median-gate)<=margin` 时补至指定数 |
| `promotion_gate/promotion_seeds` | 缓存中位数 `>=gate` 时补至指定数；与近门同时命中取较大目标 |
| `seed_list` | 协议种子的固定、有序集合；`seeds_mode=any` 必须显式提供 |
| `enabled: false` | 核心不为该协议生成计划（如随机 seed 协议），报错并给出场景 note |

- 补种子只沿原协议 seed 列表顺序补齐，不发明新 seed，不自动修改门值或淘汰候选。
  哪些场景启用近门或晋级规则完全以各场景 `scheduling.protocols` 为准，核心不保存案例差异。
- `decisions.csv` 区分 `duplicate_sequence`、`near_gate_topup`、`promotion_topup`、`reuse_complete`；
  `n_cached` 是协议种子范围内全部核验读数，`n_seeds_cached` 是其中不同 seed 的数量，`n_reused` 是计入
  当前目标 seed 的读数，`extra_cached_seeds` 也参与中位数。
- **读数聚合以 seed 为单位**（`results.median_of_seed_medians`，与打标共用）：同 seed 多次读数先取中位，
  再对 seed 取中位。一个 seed 重复跑 3 次 0.90、另两个各 0.20 → 0.20（不是 0.90）；重复运行次数只记录
  在 `n_cached`，不参与晋级/近门判断。
- 同一结果文件跨多个缓存文件登记只算一次读数；不同结果文件（不同运行）的同 seed 读数保留并合并。

## 阈值表状态与接受（调度与打标共用）

`calibrate` 产出的表带三个元数据：

| 字段 | 含义 |
|---|---|
| `status` | `ready`：对照 seed 数达标、分离度校验通过、门值有限；`provisional`：任一不满足（附 `provisional_causes`） |
| `accepted` | `false`：机器派生不能自我接受；`calibrate --update-gates` 写回场景后为 `true`（内存，需人工同步 scenario.yaml） |
| `acceptance_rule` | `accepted=true`，或表中全部已给门值与场景 `gates`（source=s00/manual）一致 |

`schedule`（补种子）与 `label` 都先做同一套核验：场景 / 引擎 / 协议口径一致、`status=ready`、门值为
有限数（NaN/inf 拒绝）、已接受。临时表一律拒绝；ready 但未接受的表只能 `label --allow-unaccepted`
做探索性标注。跨场景或跨引擎的表直接拒绝。

## 候选 × 输入版本归并与状态判定

- `label --requests`：按请求清单把作业名映射回候选与输入指纹，按「候选 × 引擎 × 协议 × 体系 ×
  **base_fingerprint**」归并首轮与补跑的不同作业名，seed 是统计单位。**同一候选 ID 改过输入后重新排期 =
  两个输入版本，分别输出两行**（`base_fingerprint` 列可辨），CLI 对多版本候选告警，要求选定一版再下结论——
  把两版结果合并成一个中位数会把 0.90/PASS 与 0.20/DROP 混成 0.55/REVIEW。只传一版清单 = 选定该版本。
  不给 `--requests` 则按作业名，兼容既有多 seed 单作业。
- **读数聚合与调度共用同一规则**（`results.median_of_seed_medians`）：同 seed 多次读数先取中位，再对 seed
  取中位。一个 seed 重复跑 3 次 0.90、另两个各 0.20 → 0.20；重复运行次数只记录（`n_readings` /
  `n_cached`），不参与统计——调度不会再因重复运行多而误判晋级，打标与调度结论一致。
- **清单即预期结果集合**：已排期但没有任何结果文件 → `INCOMPLETE`（「已排期但无结果文件」）；排了多个 seed
  只返回一部分 → **`PENDING`**（补跑未齐，不下结论；`missing_seeds` 列出缺的 seed）；有结果但读数非有限 →
  `INCOMPLETE`。首轮单 seed 分诊（预期 1、返回 1）保留原 `LOW_SEEDS` 口径。整批没有匹配结果时命令返回 1，
  `--csv` 只写表头覆盖旧文件。seed 数 <3 标 `LOW_SEEDS`。**`PENDING` / `INCOMPLETE` 行的 `s1_in_pool` /
  `s1_axis2_highconf` / `s1_ipsae` 一律为空**——下游若只筛这三列，不会把未完成或无法判定的候选提前推进；
  `median_iptm`
  保留供查看。
- **结果归属按引擎 / 协议 / 作业名 / seed 四重核对**：结果目录解析出的 job 名必须在清单中且引擎、协议一致，
  **目录里的 seed 必须等于清单中该作业的 seed**。放错目录的结果（如把 seed 1001 的输出塞进 seed 1000 的
  作业目录）不认领任何预期 seed，计入 `n_misplaced` 并在 `reason` 注明「放错目录，已忽略」——该 seed 仍按
  缺结果处理（PENDING / INCOMPLETE），不会凑成 PASS。
- **重叠的 `--results` glob 按规范化文件路径去重**：同一结果文件只计一次；来自**不同文件**的同 seed 读数是
  独立重复测量，照常保留并按 seed 取中位。
- **目录级 glob 旁混入非结果文件不会扫空**：`--results '<根>/<作业>*'` 这类目录级 glob 展开后若有目录
  （即使旁边还落了汇总 CSV 之类的文件），一律按 `**/summary_glob` 展开再由布局正则过滤。旧版只要 glob 直接
  命中了任何文件就不展开子目录——作业目录旁的一个 CSV 会让整批结果扫成 0 条、全部判成「无结果」。
- **显式空清单 ≠ 省略 `--requests`**：全部命中缓存时 `schedule` 会生成空 `requests.jsonl`；显式传入空清单的
  `label`/`geometry` 只报告「清单中没有本引擎/协议的计划作业（空清单）」，**不退回按作业名扫描**目录中的
  其他作业。省略 `--requests` 才是按作业名的兼容口径。
- `geometry --requests`：同样按「候选 × 输入指纹」归并，汇总行带 `base_fingerprint` / `protocol` /
  `engine_key` / `n_expected_seeds` / `n_missing_results` / `missing_seeds`。**给了 `--protocol` 只认该协议的
  清单作业**（同 seed 的其他协议记录不混入）；同样核对结果 seed 与清单 seed，放错目录不认领。
  **已排期但连 summary 都没有（或未被认领）的作业合成一条记录**（评估 → INCOMPLETE），不会从报告中消失。
  评估清单里复用作业的历史结果自动并入读取（`--root` 范围外的目录也纳入；与 `--root` 重叠的同一文件只收一次）。
  样本级 PASS / FAIL / INCOMPLETE；候选级四态：有判据不满足的实证或穿插 → FAIL；排了多个 seed 但有作业缺
  结果文件 → **PENDING**；无失败实证但有样本缺必需读数或解析失败 → INCOMPLETE；否则 PASS。
  **通过率以全部样本为分母**（解析失败或缺结构的样本计入分母、不计为通过）。整批无记录时返回 1，并用空表
  覆盖旧的 `geometry_summary.csv` / `geometry_samples.csv` / 报告。
- **结构按完整样本编号匹配**（`results.scan_records`）：Mol-1 / OpenDDE 把多个 sample 的 summary 与 CIF 放在
  同一个 `predictions/` 目录，文件名带 `_sample_N`。目录里存在带样本编号的结构时，**只认与本样本编号一致的
  CIF**；找不到就把 `structure` 留空——该样本进入 INCOMPLETE（`missing` 注明「缺本样本的结构文件」），
  **不会把 sample 0 的 CIF 分配给 sample 1**。目录本身是单样本（AF3 的 `seed-<s>_sample-<n>/`，CIF 文件名
  不带编号）时直接取。**同编号 CIF 只认本作业的文件**（v0.9.31）：带作业名的布局（mol1 / opendde）要求 CIF
  文件名前缀 = 本作业名——目录里混入的别作业同编号 CIF（共用目录 / 拷错位置）不认领，对不出唯一一份
  （真重复）留空；「别拿别的样本顶替」与「别拿别的作业顶替」是同一条原则。
  **summary 文件名必须与目录作业名一致**（v0.9.32 P1）：标准布局下 `<job>/seed_N/predictions/` 里的
  `<job>_summary_confidence_sample_N.json` 若写成别的作业名（重跑后缀 `J_rerun_*` / 合并目录 / 拷错位置），
  记录带 `name_mismatch`（两边名字），**登记 / 打标 / 几何 / 校准一律跳过、不认领**——修复前它会被当成目录
  作业的结果登记进缓存并复用。样本编号取文件名**末尾**那一个（候选名本身可含 `_sample_42`）。
  **标准布局下没有带编号结构就是缺结构**（v0.9.33 P1-b）：mol1 / opendde 且无 `path_regex` 时唯一合法的 CIF 是
  `<job>_sample_<n>.cif`；目录里只有无编号文件（如 `other.cif`）或多份无编号文件时 `structure` 留空，**不再走
  「单样本目录」回退去取排序首个**（修复前本地直读 / 历史目录会认领别家结构：验收 5/5、登记 5 条且结构指向
  `other.cif`、再次调度复用 5、打标 PASS）。AF3 单样本目录与显式自定义布局保持各自规则。
  有 summary 但缺结构的记录一律保留，不静默跳过；`--all-samples` 的分析因此不会再被
  「只有 sample 0 有 CIF」的情形污染。
- 「已启用且对该角色适用」的判据缺读数才算 INCOMPLETE；显式关闭（null）、仅报告、参照类判据不在
  `applies_to` 内的指标不参与判定。

## S1 双引擎同向判定（v0.9.35，2026-12-28）

`label` 是**单引擎逐行**打标：`--engine primary` 与 `--engine orthogonal` 各跑一次，三列 `s1_in_pool` / `s1_axis2_highconf` /
`s1_ipsae` 全是本引擎自身口径，**没有任何跨引擎 join**。协议层「主引擎与正交引擎同向」此前只存在于文档里，从未被算法化——
MC4R VHH 战役的 tier 表因此只检主引擎 iptm/ipSAE，正交引擎只要求姿态收敛：一个 OD 中位落在三阴性上限的候选
与两个 OD 象限 C 候选一路进 P6，靠人工审计才拦下。

`s1-concordance` 补上这一层：

| 输入 | 来源 | 用途 |
|---|---|---|
| `--primary-csv` | `pdd label --engine primary --csv` | 主引擎中位 + 三列 |
| `--orthogonal-csv` | `pdd label --engine orthogonal --csv` | 正交引擎中位 + 三列（缺则 NOT_EVALUATED） |
| `--dualaxis-csv` | 官方 `af3_dualaxis_postprocess` per-design 表 | `both_strict` / `posdom_lb` / `*_quadrant_af3` / `od_frac_hi_af3`（精确判姿态与象限；不给则由 label 三列近似，输出标 `approx_quadrant=1`） |

判定（`gates.s1`）：

```text
pose_converged     = both_strict（posdom_lb ≥ 0.8，战役口径；geometry.pose.posdom_lb_min 可覆盖）
                      无列 → 双 posdom_lb ≥ 阈；再无 → 双引擎 s1_in_pool（近似）
od_pool            = OD 设计中位 ipTM ≥ gates.s1.od_pool_floor（OD 背景设计中位 P80；无门线 → None）
od_quadrant_a      = OD 象限 == 'A'（姿态收敛 ∧ 主导簇内 ipTM ≥ axis2_highconf 占比 ≥ axis2_frac_min）
engines_concordant = pose_converged ∧ (od_quadrant_a if gates.s1.require_od_quadrant_a else od_pool)
tier: strict_od_fail    pose_converged ∧ od_pool is False          → OD 读作非结合
      strict_od_partial  pose_converged ∧ od_pool ∧ 象限非 A       → 置信不足，不入 strict_hi/mid/lo
      strict_hi/mid/lo    pose_converged ∧ concordant ∧ 主引擎 ipTM/ipSAE 分级
      other               姿态未收敛
      NOT_EVALUATED       缺 OD 中位 / 缺姿态信息（不静默放行）
```

**回归守卫默认开**：`strict_hi/mid/lo` 行必须 `od_pool=True` 且（require 时）`od_quadrant_a=True`，否则 `SystemExit`
点名候选。守卫针对的是「tier 与 concordant 列不一致」的上游产物（历史表、手工合并表）；喂入事故当天的 strict_hi 表会精确
报出 29 个漏网候选。`selftest` 第 [11] 组覆盖：同向 hi / OD C partial / OD 阴性 fail / 非收敛 other / 缺 OD 不放行 /
`require=false` 回退 / 近似模式 / 守卫对历史产物必拦。

跨引擎纪律不变：两引擎 ipTM **标度不同**，od_pool_floor 必须由 OD 自己的同分布校准给出（P0.3 判别力），不得套主引擎的线。

## 序列 liabilities 预扫（v0.10.2，2026-12-28）

一次 GPCR 激动剂 binder 战役的 P6 把同一套「糖基化 / 游离 Cys 硬剔除 + 脱酰胺 / 异构 / 氧化注记 + pI」扫描在两个战役里
各写了一份项目脚本（一份按共同 WT 算「新增」，一份因候选彼此独立只能全序列计数）。核心把它收编成**配置驱动**的入口
`pdd liabilities`，差异全部在场景 `liabilities:` 段，核心不含场景 token：

| 项 | 规则 |
|---|---|
| `hard_remove` | `glycosylation`：N-X-S/T（X≠P）；`cys_count`：Cys 数 ≠ `scaffold.qc.expected_cys_count`——少于 = 二硫残缺 → REMOVE；多于 = 游离 Cys，`free_cys_allowed=false` → REMOVE，`true` → 只注记；expected 未设 → 该规则**明确不评估**（summary 写出） |
| `reference` | `none` = 全序列计数（彼此独立的候选）；`wt` = 只算相对 WT 新增（同位置 WT 已有的不算），候选须与 WT **等长**（点突变变体），不等长直接报错、不猜比对；WT 由 `wt_sequence` 或 `wt_fasta`（场景相对路径）二选一给出 |
| `note_motifs` | NG / NS 脱酰胺、DG / DS 异构、oxMW 氧化位点、DP 断裂、polybasic（连续 ≥ `polybasic_window` 个 K/R/H）——注记级不剔除；`wt` 模式只记新增 |
| pI / MW | Biopython 可用时计算（缺失时明确写出未计算）；`pi_range` 越界只注记 |

输出：`liabilities.csv`（逐候选 verdict / remove_cause / 各基序位置 / pI / MW / notes）、`pass_candidates.csv`（PASS 子集，
**候选 CSV 原列保留**，可直接喂 `schedule` / `wetlab-pkg`）、`summary.txt`、`liabilities.json`。命令行 `--reference` /
`--wt` 只覆盖本次配置副本，**不改场景对象**。

## 湿实验基因合成打包（v0.10.2，2026-12-28）

`pdd wetlab-pkg` 把 P7 的打包脚本收编为通用命令：候选蛋白 → 宿主密码子优化核酸（默认 E. coli K12 逐残基**最频密码子**）+
可选限制位点避让 + QC + 清单。输出目录必须尚不存在（不覆盖已下单的包）。

| 项 | 口径 |
|---|---|
| QC（恒在） | 反译 == 原蛋白（标准库实现，自检与 `Bio.Seq.translate` 对拍）、读框内无终止密码子、**不添加**起始 ATG / 终止 / 标签 / 信号肽（蛋白自身首残基为 M 时核酸自然以 ATG 起始，记 `starts_with_atg`）、GC% 与极端窗口（20 nt，>70% / <30%） |
| `--codon-table` | 自定义首选密码子表（`amino_acid,codon` CSV/TSV，未列残基沿用默认）——复现历史包（不同表下 A/Q 的最频密码子不同：GCT/CAA vs GCC/CAG）或既定表达系统表 |
| `--sitefree` / `--sites` | 同义替换消除克隆位点（默认 30 种常见酶；酶名解析走 `Bio.Restriction`，无 Biopython 时用内置表）。识别位点按**双链**检测（正向 + 反向互补；回文同位只记一次 `=`），简并位点按 IUPAC 展开——只做 `dna.find(site)` 会漏掉反向取向与非回文 Type IIS 酶的位点 |
| 避让算法 | 逐个位点迭代到不动点；接受条件 = 该位点消失 ∧ 不引入新酶名 ∧ 总命中数严格减少；单密码子同义替换无解（修一处会在相邻密码子处造出新位点）时自动升级为**双密码子联合搜索**（覆盖密码子 ±1 邻域）；两者都无解 → 记残余、继续下一个，残余位点如实写进清单 |
| `--core-column` / `--core-value` | 候选 CSV 中标记核心子集的列（如 `tier`/`p7_core`）→ 额外产出 `CORE_*.fasta` |
| 输出 | `protein/<id>.fasta`、`dna/<id>_ecoli.fasta`、`dna/<id>_ecoli_sitefree.fasta`、`ALL_*` / `CORE_*` 合并 FASTA、`MANIFEST.csv` / `MANIFEST.md`（每条改动位置、残余位点、QC 列）、`wetlab_pkg.json`；候选 CSV 的附加列（tier / family / 读数）原样进清单 |

**`--set` 整值占位符还原标量**（v0.10.2）：字符串恰好只含一个占位符（`require_od_quadrant_a: "<FLAG>"`）时，`--set FLAG=false`
解析为布尔 `False`（`true` / `false` / `yes` / `no` / `on` / `off`，`null` / `none` / `~` → None）；嵌在更长字符串里的占位符仍是
纯字符串替换；数字不转换（阈值应走校准）。修复前 `--set FLAG=false` 得到字符串 "false"，下游 `bool("false")` 为真——布尔开关
根本无法用 `--set` 覆盖。

## 接口置信度 ipSAE（可选第二轴，v0.9.12）

ipTM 是叠合后的界面位置置信度；ipSAE（Dunbrack Lab）直接用 PAE、按界面残基数做 d0 归一，对「结合区域是否被
模型自信地摆放」更敏感。核心**不重写公式**：`vendor/ipsae.py` 是官方脚本的原样副本（MIT 许可，文件头声明保留，
与上游逐字节一致），`pdd_core/ipsae.py` 只做三件事——把引擎 full_data 的键名适配成官方 AF3 分支的输入
（Mol-1 / OpenDDE：`token_pair_pae` + `atom_plddt`；AF3：`pae` + `atom_plddts`，不改数值）、在临时目录里
原样执行官方脚本（PAE cutoff 10 / 距离 cutoff 10，输出不落进引擎结果目录）、解析主表取 (binder, target) 链对。

| 用法 | 配置 | 行为 |
|---|---|---|
| 只报告 | `geometry.ipsae.report: true` | `label` 输出 `median_ipsae`，`geometry` 明细输出 `ipsae` 等列；**不改变任何标签 / 判定**，缺 PAE 的样本留空 |
| S0.5 第二轴 | `gates.s05.ipsae.<engine_key>.<assembly>`（按**引擎 × 体系 × 口径**绑定，`variant` 须与 `geometry.ipsae.variant` 一致；不分引擎的简写只适合单引擎单体系场景且按 max 口径）。**阈值表不再携带 ipSAE 线**——裸线曾跨体系 / 跨引擎泄漏（`check_thresholds` 显式拒绝），ipSAE 线只属于场景 gates | `label` 取 ipTM 轴与 ipSAE 轴中**较差**的标签（任一轴越线即降级）；`s05_iptm` / `ipsae` 两列保留各轴判定。门线按行所属的引擎与体系解析——二元的线不套三元，一个引擎的线不套另一个引擎；某组合没给线 = 该组合不启用 |
| 结构级判据 | `geometry.criteria.min_ipsae: <下限>` | 每个样本低于下限 → FAIL；缺 PAE → INCOMPLETE |

- **口径** `geometry.ipsae.variant`：`max` = 双向取大（官方主表 max 行）；`asym` = binder→target 方向（asym 行）；
  `min` = 双向取小（把较弱方向的不确定性带进判定，用于复核两方向分歧大的候选——**建议先作复核列、不急于立门**）。
  明细列同时保留 ipsae_asym / ipsae_reverse / ipsae_max / ipsae_min；`label` 并排输出 `median_ipsae_max / asym / min`
  与 `ipsae_variant`（判读口径写在列名 / 列值里）。聚合与 ipTM 相同（同 seed 取中位，再对 seed 取中位）。
- **PAE 覆盖下限** `geometry.ipsae.min_seed_coverage`（默认 0.6；**显式 `null` 同样按 0.6 解释**）：ipSAE 轴启用时，
  可判 seed 占比低于下限 → **INCOMPLETE**（不给 S1 晋级信号）——防止「5 个 seed 只有 1 个带 PAE」的候选带着
  ipTM 的 PASS 混过筛选；覆盖足够但仍有 seed 缺读数时照常判定并在 reason / `ipsae_missing_seeds` 注明
  （可判 seed <3 同样标 `LOW_SEEDS`）。
- **历史复用连同原料核验**（v0.9.16；v0.9.17 收紧）：ipSAE 门已启用的引擎 × 体系，`cache` 登记（含 schedule→cache
  流程）会同时记录 PAE 与结构的路径 + sha256；复用时 `reused_assets` 逐文件核验——内容被改（sha 不符）、文件被
  改名 / 删除、或解析结果与登记路径不一致，一律**拒绝打标**（这类改动可以静默操纵 PASS ↔ DROP）。
  summary 的核验沿用原规则（sha 不符拒绝、缺失按缺结果）。**旧格式缓存**（v0.9.15 及更早，只登记 summary 哈希、
  没有原料字段）的复用**文件**不参与 ipSAE——磁盘上未经登记核验的 PAE 不可信：跳过是**逐文件**的（v0.9.19，
  不是按 seed）——同 seed 带原料的复跑 / 新结果照常计算；整个 seed 没有任何可算读数才按缺原料处理（INCOMPLETE /
  覆盖下限照常生效），seed 有部分读数时在 reason 注明。`geometry` 同步剥离这些文件的 full_data；重新 `cache`
  登记后恢复参与。**同名同 seed 的多批复跑登记全部保留**（v0.9.18）：清单同四元组的多行不再互相覆盖，
  每批都是独立重复测量、按「同 seed 先取中位」合并——只保留一行会让取舍取决于清单传入顺序，标签可以因此翻转
  （DROP ↔ PASS）。**结果归属一套规则**（v0.9.19，`label` 与 `geometry` 共用 `claim_scan_record`）：
  ① 结果文件命中复用路径索引 → 按**登记行**认领，该登记行的引擎 / 协议即文件归属——与本次评估不符（其他引擎 /
  协议的已登记结果）→ 跳过并注明（不顶替本轮尚未返回的新作业、不稀释本轮读数）；② 未命中 → 按 引擎 / 协议 /
  作业名 / seed 四重核对，回退命中复用行时须核对本行登记路径与实际文件一致；③ 都没有 → 放错目录 / 未登记，
  不认领。**核验范围同样限定选中的引擎与协议**（v0.9.20）：路径索引保留全清单（识别外来文件），
  但 summary / PAE / 结构的哈希核验只对本次引擎与协议的复用文件执行——合并清单里其他协议的文件损坏
  （内容被改、原料缺失）不再中断本次协议的评估（其文件本就被归属规则跳过，不参与读数；本协议内的损坏
  仍照常拒绝）。CLI 侧的「已复用文件数」统计与核验**同一口径**（v0.9.21，`label` 按解析后的协议、`geometry`
  按 `--protocol`；v0.9.22 进一步限定到**所选 seed 子集**）——其他引擎 / 协议 / seed 子集之外的文件损坏不会
  让本次评估报错退出，统计数字只计实际纳入（已核验）的文件。**seed 子集口径的认领过滤**（v0.9.23）：thr 表
  按 seed 记账且清单里存在缺 seed 的旧式行（或 thr 排除了部分计划 seed）时，复用文件在**认领时按登记行的
  seed 判断**——缺 seed 的旧记录无法确认归属 → 跳过并在 reason 提示重新 cache 登记（未经核验的 summary
  不会被认领；thr 不带 seeds 的旧口径不受影响，legacy 清单照常核验参与）。**同路径新旧重复登记**（v0.9.24）：
  同一路径在新旧清单都登记且归属一致（指纹一致，或旧清单不带指纹）时，索引**优先保留带 seed 的行**——
  认领与核验不随 `--requests` 传入顺序变化（旧行覆盖新行 → 子集口径漏读）；双方都带指纹且不同才是真冲突
  （报错拒绝）。**无法确认归属的旧记录计入候选完整性**（v0.9.24 P1-b）：候选仍有被跳过的旧式计划记录
  （3 条带 seed + 2 条旧记录 ≠ 完整 5/5）→ 该候选不判「批次齐全」——s05 标签照常（按已核验读数），但
  **S1 晋级列留空**并在 reason 注明。**未确认从清单统计**（v0.9.25 P1）：旧式计划记录是否未确认**从清单
  判定而非依赖扫描**——旧文件缺失或不在 `--results` 范围内时扫描层遇不到它们，完整性判定照样计入
  （同一路径已被带 seed 新版记录确认的旧行属重复登记，去除后再计数）。**同路径异哈希 = 登记冲突**
  （v0.9.25 P2-b）：同一文件修改前后分别登记（同指纹、两个不同非空 summary 哈希）→ 显式报错要求选定
  一个有效版本（用最新登记重新生成清单），不再随清单顺序静默择一。geometry 的子集判定与 label **共用
  同一套规则**（v0.9.24 P2）：
  显式选 seed（`--seeds`）且清单含缺 seed 的旧式行时同样收紧——全旧清单 + `--seeds` 子集运行时子集外的
  旧文件不核验（其损坏不中断子集评估）。**缺失记录合成前去重**（v0.9.25 P2-a）：某行登记的文件已被其他
  登记行（同路径的带 seed 新版行）确认读取时，不再为重复行合成缺失记录——同一路径的新旧清单并存不再
  误报「缺 N 份」；子集口径下缺 seed 的旧式行也无法确认归属，同样不生成缺失记录。**缺失 seed 按「引擎 ×
  协议 × 作业 × seed」四元组记账**（v0.9.20，`geometry.collect_records`
  的 covered 集合）：合并多协议清单时，一个协议的结果不得盖掉另一协议清单行的缺失标记——否则缺 seed 的
  候选会被判成「全部到齐」的 PASS（正确行为：缺结果记录照常合成，候选级 PENDING）。**seed 子集评估的
  预期记账**（v0.9.23）：expected 按所选子集记（`n_expected_seeds` = 子集大小），「本轮未选择」的 seed
  与「已选择但未返回」在 reason 里分开表述——2/2 的子集不再误报 2/5 PENDING；**S1 晋级信号保留完整批次
  要求**：子集评估保留 s05 标签（便于小规模分诊）但 `s1_in_pool` / `s1_axis2_highconf` / `s1_ipsae` 留空，不会凭
  2/5 的子集把候选推进 S1。
  登记与解析都可能以相对路径形式出现，路径比较前统一规范化——同一文件不再因写法不同被误报
  「与登记不一致」。
- **缺 PAE 不静默放行**：第二轴启用后，一份可计算的 ipSAE 读数都没有（引擎没输出 full_data）→ `INCOMPLETE`；
  部分 seed 缺读数 → 用其余 seed 判定，`ipsae_missing_seeds` 与 `reason` 注明（可判 seed <3 同样标 `LOW_SEEDS`）。
- **full_data 完整性是共享校验**（`identity.full_data_problem`，v0.9.32 P1-b；v0.9.33 补 ±inf）：JSON 可解析、
  `pae` / `token_pair_pae` 须为全元素**有限**数值的方阵、`atom_plddt` / `atom_plddts` **若提供**须为一维**有限**
  数值列表（字段缺失是合法布局；NaN 与 ±inf 都算无效——`1e999` 读进来就是 inf，修复前这类文件能验收 5/5、
  登记复用、打标 PASS）。**只要配对了 full_data 文件就必须有效**——不管政策是否要求 PAE：文件在却损坏
  一律不登记并报错（提交清单模式），否则坏文件会登记成功、下一轮全量复用，直到打标才 INCOMPLETE。
  `accept_check.py` 与登记共用同一函数。
- **S1 第三列 `s1_ipsae`**（v0.9.29 形态 A）：复用场景 `gates.s05.ipsae` 的同引擎、同体系、同口径既有门线
  判三态 PASS / REVIEW / DROP（当前复用既有线，**独立验证待完成**）；阈值表**不含** `s1_pool_floor` /
  `s1_axis2_highconf` 任一门时列留空（阈值表无 S1 门 = 不评估 S1，与既有口径一致）。
  **三列同一留空口径**（v0.9.31 P1）：seed 子集 / 未确认旧登记 / PENDING / INCOMPLETE 行三列**全空**
  （修复前终判分支只看「有没有 S1 门」，把 ip_state 写回第三列——前两列空、第三列 PASS）。
  **晋级口径 = `s1_in_pool` 且 `s1_axis2_highconf` 且 `s1_ipsae` 未被策略否决**。
  **前两列是候选级预筛**：同一个候选级 ipTM 中位数分别对两个门值比较，不是结构分析规范 §5 gate v2 的
  「主导簇收敛 + 簇内高置信占比」双轴本身——正式双轴若在外部脚本计算，须按（候选, base_fingerprint,
  引擎, 协议, 体系）关联，未关联的候选保留待判。
- **汇总口径**（v0.9.31）：`s1_ipsae_veto` = 按策略被否决的全部候选；`s1_ipsae_newly_vetoed` = 其中
  **前两列原本都过门**的（评价 ipSAE 的增量价值只看这一组——前两列本就失败的 DROP 不算 ipSAE 的功劳或代价）；
  `s1_ipsae_review` = 非 PASS 但未被否决的（REVIEW 不触发自动否决，报告与 PASS 分开）。多版本候选带
  版本标识 `candidate@指纹前 8 位`。
  **导出表可还原当次决定**（v0.9.32 P2）：CSV 增 `s1_ipsae_veto_policy`（策略）、`s1_ipsae_vetoed`
  （逐行按生效策略算出的 True / False；未评估留空，不与「明确未否决」混淆）、`manifest_verified`
  （是否传了清单；`False` = 兼容口径，完整性未核实）。**`manifest_verified=True` 只表示「传了清单」**，
  不等于完整性已核实：待回传、未确认的历史登记、seed 子集同样为 True——下游不能单凭这一列当完整性证明，
  要看行本身的标签与 `n_unconfirmed` / 子集提示（**v0.9.34 起 `n_unconfirmed` 也进导出表**，此前只在 `reason` 文本里）。策略字段写在每一行（含 PENDING / INCOMPLETE），
  `gates.s1.ipsae_veto` 写 `off` 时**加引号**（YAML 会把裸 `off` 解析成布尔 false——核心按 off 处理，
  写成 `true` 则明确报错）。
- **否决策略 `gates.s1.ipsae_veto`**（v0.9.30，可配置）：`drop`（默认）= 仅弃置级否决，复核级进
  `s1_ipsae_review` 留痕；`review` = 弃置级与复核级都否决；`off` = 不否决（`s1_ipsae` 仍计算并列出）。
  **无论策略如何，`s1_ipsae` 非 PASS 的候选都有记录**（veto 或 review 二者之一）——ipTM / ipSAE 分歧候选
  是最有信息量的实验对象。未设线的引擎 × 体系与 PENDING / INCOMPLETE 行不受任何策略影响（列留空）；
  validate 拒绝「非 off 但没有任何 ipSAE 线」的空转配置。**线本身的证据状态**用线节点的 `status`
  标注（如 `provisional_discard`）：数值照常生效，但暂定线配的否决策略应取宽档（drop / off），
  待实验回验后再收紧。
  只报告模式下缺 PAE 是预期情形，仅留空、不告警。
  **`gates` / `gates.s1` 写成字符串时明确报错**（v0.9.33 P3）：validate 先确认两级节点都是映射再做 `off` 归一，
  类型不对时抛 `ScenarioError`（修复前是 AttributeError 栈）。
- **PAE 文件定位不猜**（`results.full_data_path`）：缺省由 summary 文件名推得（`summary_confidence` →
  `full_data`）；带样本编号的记录只认自己的 full_data，本样本缺了就是缺，**不拿同目录别的样本的 PAE 顶替**；
  文件名不带编号的 AF3 单样本目录才允许兜底 glob，且只在唯一命中时采用。实验室 AF3 布局
  （`<name>_confidences.json`）用 `engines.<key>.results.full_data_glob` 显式指定（支持 `{sample}`）。
- **三条硬约束**：① Mol-1 / OpenDDE 须以 `--need_atom_confidence true` 运行才有 full_data；② **跨引擎绝对值
  不可比**（各引擎 PAE 标定不同），门线必须按引擎分别标定，`calibrate` 的分位规则不派生 ipSAE 线；
  ③ 补种子（`schedule`）仍只看 ipTM 轴，ipSAE 轴只参与打标判定——`scheduling.protocols.<协议>.near_gate /
  promotion_gate` 只接受 ipTM 轴的门（`SCHEDULING_GATE_KEYS`），写 ipSAE 线会在 `validate` 与运行期被拒，
  场景调度表（`scenario_thresholds`）也不带 ipSAE 线。
- **按引擎 × 体系标定**：`gates.s05.ipsae` 的两层键分别是 engine_key 与体系名（都须已声明）。同一引擎的二元 / 三元
  复合物 PAE 分布不同（三元里多出 G 蛋白链），不同引擎之间更不可比，所以一条线只对它标定时的那个组合生效。
  查找顺序：阈值表的 `s05_ipsae_*`（表自带 engine_key / protocol 校验）→ `ipsae[引擎][体系]` → 不分引擎的简写。
- **对拍与代价**：`selftest [9]` 用合成复合物把封装与官方 CLI 子进程、与常数 PAE 的闭式解逐值对拍；另在两个
  真实项目的既有官方产物上核对过（Mol-1 20 seeds 基线、AF3 630 个样本），逐值一致。进程内约 0.3 s/份
  （体系越大越慢）；只报告模式对每份含 PAE 的结果都会付这个代价，大池子请按需开关。

## 关键设计约定

1. **统计单位 = seed；协议固定 s×1**。sample 是伪重复（同 seed 的多个 sample 共享 featurization 与模型条件，
   仅重掷扩散噪声，不独立；ICC 实证见 SKILL.md §7）。schema 把 `protocols.*.samples` 约束为 **maximum=1**，
   写成 >1 直接校验失败——历史 5×5 那类批次不会再产生。结果解析默认只取 `sample 0`（引擎按
   `ranking_score` 降序落盘，sample 0 即该 seed 的最优样本）。历史的多样本输出不重跑，按 seed 聚合即等价；
   `geometry --all-samples` 只用于**同一 seed 内姿态是否一致**的诊断，样本计入通过率分母但不当作独立观测。结构文件按**完整样本编号**匹配，缺本样本 CIF 的样本
   进入 INCOMPLETE，不拿别的样本的结构顶替。
2. **顶层类型跟随引擎**：`engines.*.top_level`（list/dict）必须与该引擎历史可用输入一致——
   写错会在引擎的预处理阶段才报错，白等很久；`build-controls` 会做落盘校验。
3. **MSA 封装跟随引擎**：Mol-1 / OpenDDE 写 `unpairedMsaPath`（路径）；AlphaFold3 v1 写
   `unpairedMsa` = A3M **正文**（`msa_delivery: inline`，缺省，**当前入口**），v2 可改 `msa_delivery: path`
   写 `unpairedMsaPath`（**备用**：路径一律写**绝对路径**，因为 AF3 从 JSON 所在目录解析相对路径，相对
   `--out` 生成的输入会找不到 A3M）。同一链只写一种封装；配对 MSA 用 `pairedMsa: ""` **显式禁用**，
   不能写 `pairedMsaPath: ""`（官方解析后成为「未设置」，数据管线拒绝只设了一半的字段）。
   `build-controls` 落盘校验按字段类型分支：路径查文件存在，内联查 A3M 正文与 query 一致；`--dry-run`
   在 query-only A3M 尚未落盘时也能预览内联正文。
4. **对照 seeds 按协议绑定**：`control.seed_list_by_protocol[协议]` → `control.seed_list`（仅当
   `seed_list_protocols` 未声明或包含该协议）→ 协议自身 seeds。对照已按协议绑定时，未绑定的协议用其
   **全部** seeds（`n_seeds` 不截断）。`calibrate` 先识别对照再按对照自身 seed 集过滤，对照的自定义
   seed 不会被协议 seeds 预过滤丢掉；清单 / 阈值表的 `seed_source`、`seeds_expected` 可核。
5. **残基配对按序列比对**（`geometry.align_pairs`，官方 `PairwiseAligner`）：设计构建体与实验
   结构的编号体系常常不同（且嵌合构建体在不同区段偏移不同），按残基号配对会静默配错。
6. **叠合与 SASA 一律用官方实现**（`Bio.PDB.Superimposer` / `ShrakeRupley`），不手写 Kabsch。
7. **重复测量**：`calibration.background.duplicate_policy` 默认 `pool_seeds`——同一 binder 序列在
   多个 job/层重复出现时合并全部读数后取中位（顺序无关）。`keep_first` 是旧口径，顺序相关且丢弃
   测量信息，仅为复现历史数字保留。
8. **参照类判据有角色**：`geometry.reference.applies_to` 限定 `binder_rmsd_vs_ref` /
   `contact_recall` 只对哪些角色生效（默认 `["control","candidate"]`；同序列对照验证通常设
   `["control"]`）。记录角色默认按候选名是否命中 `calibration.controls` 自动判定。
9. **不静默放行**：占位符未解析、MSA query 与序列不符、MSA 记录数与声明不符、id 与目录不符、
   协议引用不存在的引擎/体系、靶点序列长度与声明不符、阈值表口径不符或未接受、读数非有限数、
   已启用判据缺读数——全部报错或显式标 INCOMPLETE。

## 语义校验清单（schema 之外）

| 检查 | 说明 |
|---|---|
| `id` == 目录名 | 避免场景注册表歧义 |
| 靶点序列可解析且长度与 `construct.length` 一致 | 防陈旧配置 |
| 体系链 id 唯一；`source=design` 只能用于 `role=binder` | 防错链 |
| 协议引用的引擎/体系必须已声明 | 防悬空引用 |
| 阳性对照缺失 | 报错（schema 允许无阳性，但 §7.6 要求注记降级路径） |
| 对照 `seed_list_protocols` / `seed_list_by_protocol` 引用的协议必须存在；seeds 不重复、不少于 `n_seeds` | 防对照 seeds 悬空 |
| `dedup_by=binder_sequence` 需要 `inputs_glob` | 去重需要序列来源 |
| `liabilities.reference=wt` 须给且只给一个 WT 来源；`wt_fasta` 存在；`reference=none` 不得再给 WT；`pi_range` min < max | 相对 WT 口径只在 wt 模式生效（v0.10.2） |
| `gates.*.source=s00` 但背景为空 | 矛盾 |
| `geometry.reference.structure` 存在 | 防悬空参照 |
| `scaffold.qc.cys_pair_check=true` 至少给一条判据 | 防空判据 |
| `refinement.position=end` | 与定稿冲突（放在全部筛选之后会失去验证基准） |
| `results.layout=custom` 必须给 `path_regex` | 防解析不到结果 |
| 靶点 MSA query == 靶点序列；记录数 == `msa.n_seqs` | 防错配 MSA 静默产出错误读数 |
| `scheduling.<协议>.seed_list` 必须与原协议种子集合一致；近门/晋级参数彼此配套 | 防调度发明新 seed |

## 扩展点（核心不改）

| 需求 | 做法 |
|---|---|
| 新靶点/骨架/引擎/协议 | 只改 `scenario.yaml` |
| 新链数体系（三元/四元/…） | `assemblies` 增加条目（链 id/角色/来源） |
| 新输出布局 | `engines.*.results.layout=custom` + `path_regex`（含 job/seed/sample 命名组） |
| 新读数键名 | `engines.*.results.metric_keys` |
| 新 MSA 封装 | `engines.*.msa_delivery`（inline / path） |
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
| liabilities（v0.10.2） | 战役 P6 的项目脚本 `c3_liabilities_scan_vhh.py`（真实 15 候选 + 阳性参照） | 16 条 verdict / 糖基化位点 / 注记基序集合 / pI（8.62–9.74）**全部一致**：13 PASS / 3 REMOVE（N52 NSS、N28 NIS、N100 NSS） |
| wetlab-pkg（v0.10.2） | 战役 P7 的 `p7_wetlab_pkg.py` + `p7_sitefree.py`（最终 9 候选） | 用 `--codon-table` 指定项目原表时最频密码子 DNA **9/9 逐字节一致**；位点避让改动数 2–4 条 / 候选、残余 0，与项目结果同数或更少（核心按双链 + 简并检测接受，个别密码子选择不同；项目脚本在一条上留有 `@352 G/T->alt` 的残余记号，核心无）。项目原表 A/Q 与频率表最频不同（GCT/CAA vs GCC/CAG），默认按频率表 |
| AF3 MSA 内联 | 项目历史 AF3 输入（内联形式） + 部署源码 `folding_input.py` | 重建的靶点 MSA 正文与历史输入、源 a3m 三者逐字节一致；官方解析逻辑按原文使用内联正文，`unpairedMsa`/`unpairedMsaPath` 互斥 |

## 已知限制

- 引擎**跨运行不可复现**（同一输入+同一 seed 在不同 job 读数不同）——这不是核心缺陷，但阈值
  不确定度必须计入；`calibrate` 会输出 `between_run_sd_median` 供场景注记。
- 接触计算是 O(残基 × 原子) 的精确实现，未做空间索引；大体系批量会慢（可接受，勿为此改算法）。
- `buried_sasa` 依赖 `Bio.PDB.SASA`；缺失时该指标为 `None`——若该判据已启用则判 INCOMPLETE，不再静默跳过。
- 核心不调度 GPU、不跑引擎：它只生成输入、解析结果、计算判据。运行器由各场景自己的脚本负责。
- 官方 AF3 解析器本地不可运行（需编译 `alphafold3.cpp`），内联输入的部署端冒烟由案例待办跟踪。

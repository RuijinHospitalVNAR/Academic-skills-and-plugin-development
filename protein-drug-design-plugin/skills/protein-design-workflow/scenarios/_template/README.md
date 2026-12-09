# 场景模板（`_template`）

复制本目录为 `scenarios/<你的 id>/`，改 `scenario.yaml` 的 `id` 与内容即可接入。
**核心代码不需要任何修改。**

## 步骤

1. `cp -r _template <新id>`，把 `scenario.yaml` 里的 `id: _template` 改成 `<新id>`（必须与目录名一致）。
2. 逐段填写必填段：`scaffold` / `target` / `assemblies` / `engines` / `protocols` /
   `calibration` / `gates` / `docs`（schema 的 `required` 会逐项报错）。
3. 校验：
   ```bash
   python3 ../../core/pdd.py validate --scenario <新id> --set WORKSPACE_ROOT=<你的工作区>
   ```
4. 需要时补 `sequences/`（FASTA）与 `metrics.py`（场景特定指标）。在 `scheduling.protocols` 配首轮种子数；
   只有同靶点同协议的 seed 噪声已测量时才设 `near_margin`，不得借用其他靶点数值。
5. 写 `README.md`：使用说明、配置示例、每个数值的实证来源、局限。提交命令按
   `schedule` →（运行引擎）→ `cache --requests requests.jsonl ...` → `schedule --cache ...`（补种子）→
   `label / geometry --requests evaluation.jsonl`（含已复用 + 新提交作业，不漏算复用的 seed）衔接；
   核心只生成输入，不启动 GPU。相同序列不同 ID 在提交前合并，同序列不同 MSA/靶点/引擎版本不复用缓存。

## 常见报错与含义

| 报错 | 含义 / 修法 |
|---|---|
| `未解析的占位符: X` | 路径里的 `<X>` 没给值 → `--set X=...` 或环境变量 `PDD_X`（占位符名须全大写且 ≥2 字符） |
| `id=... 与目录名 ... 不一致` | 改 `id` 或目录名 |
| `target.construct.length=... 与实际序列长度 ... 不一致` | 序列文件换了没改 `length` |
| `靶点 MSA query 与靶点序列不一致` | MSA 配错（会静默产出错误读数，必须修） |
| `target.msa.n_seqs=... 与文件实际记录数 ... 不一致` | MSA 换版本没改 `n_seqs` |
| `protocols.X: 引用未声明的引擎/体系` | 引擎/体系键名写错 |
| `calibration.controls: 无阳性对照` | 没有阳性锚 → 要么补一个，要么在 `docs.limitations` 写明降级路径 |
| `refinement.position=end` | 与定稿冲突（放在全部筛选之后会失去验证基准） |
| `顶层应为 list/dict` | 引擎的 `top_level` 与历史可用输入不一致（写错会在引擎预处理阶段才炸） |
| `seeds_mode=any ... 显式 seed_list` | 新计划必须可复现；历史任意 seed 只能在完整输入核验后登记 |
| `缓存结果缺失或内容已改变` | 不强行复用，检查文件或重新登记；不得删除完整性校验 |
| `seed_list 必须与原协议种子集合一致` | 新 seed 集合属于新协议，须重新评估门值；不能用补种子绕过 |

## 三个已接入场景可作参考

- `mc4r-vnar`：de novo + 三元 + 几何硬门 + 候选池（最完整）
- `glp1r-vhh`：双引擎（Mol-1 + AF3）、多链对照（Fab）、随机 seed 协议、`exclude_globs`
- `tnfr1-vhh`：亲和力成熟映射到同一级联词汇、几何门未启用、大量 `extras`

# 结构预测引擎部署与双轴四象限分析详规（§2–§5）

## 2. Mol-1 批量推理（2026-11-05 起主引擎）

### 2.1 部署快照（已就绪）

| 项 | 值 |
|---|---|
| 仓库/环境 | `<WORKSPACE_ROOT>/Mol-1` + conda env `mol1` (py3.12, torch2.13+cu130) |
| 启动包装 | `bash <WORKSPACE_ROOT>/Mol-1/run_mol.sh <cmd>`（内置 MOL_ROOT_DIR/PATH/CUDA_HOME=12.8/本地 MSA API） |
| 权重 | `data/checkpoint/mol-1-base.pt` (2.3G, Apache-2.0 可商用) |
| 本地 MSA | `msa_server/` ColabFold 协议 MMseqs2 server（uniref30_2202 + colabfold_envdb_202108，共 615G 索引），127.0.0.1:8080/api，cron 守护自愈；`MOL_COLABFOLD_API` 注释掉即回退线上 |
| 诊断 | `bash run_mol.sh doctor` |

### 2.2 输入 JSON（mol dialect）与 MSA 策略

```json
[{"name": "cand_0001", "modelSeeds": [101, 202, "..."],
  "sequences": [
    {"proteinChain": {"id": ["A"], "count": 1, "sequence": "<binder>",
                      "unpairedMsaPath": "<query-only.a3m>"}},
    {"proteinChain": {"id": ["B"], "count": 1, "sequence": "<受体>",
                      "unpairedMsaPath": "<受体a3m>"}}]}]
```
- **MSA 语义与 OD/Protenix 系完全同源**（同代码）：任一链缺 MSA 路径（或不存在）→ 整 job 全链重搜；**binder 空 MSA 链必须给 query-only a3m**（`>query\n{seq}`，深度 1）实现静态使用；链 `id` 必须 list[str] 且 len==count
- 同靶候选**共享受体 MSA 文件路径**（不内嵌），binder 链 query-only——延续两阶段模式"特征先行"
- PDB/CIF → 输入 json：`mol json --input <cif> --out_dir <dir>`

### 2.3 批量推理命令（多卡每卡单进程）

```bash
CUDA_VISIBLE_DEVICES=<g> bash <WORKSPACE_ROOT>/Mol-1/run_mol.sh pred \
    -i <job_list.json> -o <outdir> \
    --use_template false --use_seeds_in_json true --use_msa true --sample 1 \
    --need_atom_confidence true
```
- ⚠️ **`--use_seeds_in_json true` 必带**：默认 seeds=101 忽略 JSON modelSeeds（2026-11-04 踩坑）
- ⚠️ **`--need_atom_confidence true` 必带（2026-11-17 GLP11R 踩坑，用户纠正）**：控制 dumper 落盘 `*_full_data_sample_<k>.json`（含 per-residue **PAE 矩阵** + plDDT）。漏掉则输出只有 cif+summary 标量，**ipSAE 无法计算**——曾误判为"引擎输出格式不含 PAE"，实际是本开关遗漏（TNFR1 实证：full_data → tools/ipsae.py 官方口径 ipSAE，C0.5 ipTM/ipSAE 双轴即由此而来；dumper.py L265-281）。任何需要 ipSAE/PAE 的分析（双轴弃置、ipAE 代理、界面误差图）都必须带此开关
- **`--sample 1`**：sample 伪重复 ICC 实证（统计单位=seed，同预算 seeds×1.8-2）
- `--use_msa`：输入已带全 MSA 路径时无影响；binder 库批量建议显式 false + 预置 a3m（本地 server 免排队）
- 性能（4090 实测）：175tok ~62s/seed、644tok ~150s/seed；峰值显存 4.6-13GB，24G 卡单卡可并行 1-3 job

### 2.4 输出布局（mol layout，后处理按此解析）

```
<out>/<job>/seed_<s>/predictions/
    <job>_sample_<k>.cif                          # 结构, 样本按 ranking_score 降序 (sample_0 最优)
    <job>_summary_confidence_sample_<k>.json      # iptm/ptm/ranking_score/chain_plddt/has_clash...
    <job>_full_data_sample_<k>.json               # ⚠️ 仅当 --need_atom_confidence true: per-residue PAE + plDDT (ipSAE 原料)
```
⚠️ [待校准/待实证] ① summary 的 chain_pair_iptm 字段有无待确认（S3 三元 gate 依赖，无则从 full_data PAE 算）；② 链序是否 A=binder B=受体（AF3 实证 A=binder，Mol-1 未验）；③ 输出是否含近接触假象（AF3 无弛豫 2.0-2.5Å 近接触，Mol-1 待测——clash 硬剔 <1.5Å 沿用，<2.5Å 剔除判据 [待校准]）

### 2.5 部署坑（全部实踩）

| 坑 | 规避 |
|---|---|
| nvcc 版本 | 系统 /usr/local/cuda→11.5 不可用；CUDA_HOME=/usr/local/cuda-12.8（run_mol.sh 已封装） |
| ninja PATH | torch 扩展编译 subprocess 找 PATH 里的 ninja；用绝对路径调 mol 时 envs/mol1/bin 须在 PATH（run_mol.sh 已封装） |
| sm_89 警告 | doctor 报 RTX4090 "NOT SUPPORTED"——实为 sm_86 二进制兼容可跑，已实证 |
| 进程清理 | 本机存在外部进程清理（setsid 也被杀，无 OOM 痕迹）；长任务用工具托管后台或 nohup 前台快返回 + 30s 后 `nvidia-smi --query-compute-apps=pid` 验证上 GPU |
| MSA server 冷启动 | 重启后首查询慢（page cache 预热）属正常；跑一条热身序列 |
| **PAE/full_data 缺失**（2026-11-17）| 命令漏 `--need_atom_confidence true` → 只落盘 cif+summary，ipSAE 不可算且易误诊为"引擎不支持"；**凡涉及 ipSAE/PAE 的分析，启动命令必带此开关**（见 §2.3） |
| JSON schema 用 AF3 `proteinChain` | **mol 原生 dialect 才读 `modelSeeds`**（`protein` 平铺字段）；AF3 兼容层 `proteinChain` 格式下 modelSeeds 被忽略 → 每 job 只跑 1 个默认 seed（2026-11-17 GLP1R triage 实证：d00002/d00450 同跑 seed 19090）|
| **输入 json 顶层必须任务列表**（2026-11-20）| 单任务也要 `[j]` 包裹——顶层 dict 被 msa_search 遍历 key 出 `TypeError: string indices`，每 job ~36s 快速失败全灭（102 348 job 实证 3.5h 全军覆没）；**本机多任务 shard 天然合规会掩盖此坑，单任务拆分文件必查顶层类型** |
| **全局 seed 池机制**（2026-11-20）| `--use_seeds_in_json` 只取 `json_data[0].modelSeeds` 作全局池，所有 job 共用（inference.py:579）；各 job 自身 modelSeeds（除首）被忽略——混合池 shard 会超配（GLP1R shard2 池50 混入 T2 池15 job → 51 个超配 +1,785 seeds，多算不错杀）；精确 seeds 语义用单任务拆分 |
| **远端放量前三验**（2026-11-20）| ①1 job 冒烟：首 job 产出 cif+summary 双件后才推全量；②宣布部署/启动成功必须三验（pgrep 进程 + ls 产物 + 日志尾部），不许凭发射动作宣布完成；③跨会话部署状态以远端实测为准，不信本地记忆。五类失误全案见 GLP1R handoff「Agent 行为教训索引」。**执行层通用规则（派单 / 判活 / 判完成 / 回传 / 清理 / 排错索引）见 [`remote-compute`](../remote-compute/SKILL.md)；本表只保留引擎特定坑** |

### 2.5b 多服务器多任务联合运行命名约定（2026-11 实战收敛：TNFR1 C0.5/C1 三端 + GLP1R C1 本机+101+102；2026-11-21 固化入技能）

| 对象 | 约定 | 实战例 |
|---|---|---|
| 任务名 | `{体系}{阶段}_c{池序号NNNNN}` **全局唯一含池序号**——任一端产出合并无需改名 | `p2_c00507` / `c1_g0123` |
| seeds | **阶段预分配不重叠区段**（防跨阶段合并混算） | C0.5 用 87231-35 / C1 用 87236-60 |
| json 目录 | `{阶段}_{版本/端别}` 三段法：本机路径版 `_local` / 容器路径版 `_remote` / 端别段 `_102`/`_105` / 本机专属抽取段 `_local_run` | `c05_local_run` / `redist/remote_jsons` |
| shard | `shard{n}_gpu{n}.json`（分片号=GPU 号，一卡一片） | `shard3_gpu3.json` |
| 输出目录 | `{阶段}` 直接寻址；里程碑任务可语义命名 | `mol_c05` / `mol_c1` / `out_592` |
| 守护脚本 | `{阶段}_{端别}_{职能}.sh`；同职能多轮加字母后缀 | `c1_101_watchdog.sh` / `c05_keepalive_b.sh` |
| flag 文件 | `{语义事件}.flag` = **跨进程/跨会话信号**，下游链按 flag 触发（watch→flag→next） | `c134_done.flag` / `102_recovered.flag` |
| 任务日志 | `{任务名}_gpu{g}.log`；失败追加 `failures.txt`（台账式） | `p2_c00063_gpu2.log` |
| 完成标记 | runner 终行打 `ALL_{阶段}_{端}_DONE GPUs=… total=N`——完成判定认终结标记 | `ALL_C1_101_DONE` |

**铁律：任务名 / seed / seeds 区段三者在任一端不得重复——重名 = 输出目录互覆**（多端并行写同一 out 时尤甚）。跨端分发前先对账：目标端无同名任务目录、本端 seeds 区段未被占用。

### 2.6 AF3 归档段（已退役→保险丝，触发条件见 workflow §7.5）

历史部署：官方源码版无 `--num_seeds`（seeds 全写 JSON modelSeeds）；`--num_diffusion_samples=1` 必带；权重 `/data1/PRODB3/models`；XLA jax_cache 复用。历史输出布局 `aneo100s`（§5 后处理仍支持，用于分析 AF3 存量数据）：`{out_root}/{target}_100s_c{NNNN}/seed-{s}_sample-{k}/` 下 `model.cif` + `summary_confidences.json`；顶层巨型 `{cand}_confidences.json` 传输时排除（151 候选 28GB→3.9GB）。AF3 标度历史判据锚点：聚类池下限 ipTM≥0.40 / 轴二高置信门 0.65 / S0.5 弃置线 0.4 复核线 0.65——**Mol-1 上全部 [待校准]**。

## 3. Protenix v2

本项目 Protenix 以两种形态使用：
1. **AnewOmni 管线内 cofold 验证**：候选生成后由 protenix 子进程做复合物预测验证，
   `--gpu_ids` 指定显卡；protenix server 冷启动显存低（按需加载）属正常启动序列
2. **独立预测**：用 `protenix-v2`（9/4 已验证跨模型续跑安全）
   ⚠️ 独立批量部署参数（MSA 预计算入口/多卡分发）以官方 `protenix --help` 与 docs 为准，本 skill 暂未固化

## 4. OpenDDE v1.1.1（<TOOLS_ROOT>/OpenDDE-git）

Aureka 开源 Drug Design Engine（AF3 系扩散模型，Python 3.11-3.13，本地 venv 已装好）。

- **CLI 子命令**（`runner/cli.py` + `runner/batch_inference.py`）：
  - `doctor`：环境自检（先跑这个）
  - `msa` / `mt` / `prep`：**MSA/模板/预处理先行**（对应"先跑 MSA"阶段；需 HMMER/Kalign、数据库与网络，勿假设本机现成）
  - `pred` / `json`：批量推理（对应"再批量推理"阶段）
- **点分配置键**：`--model.N_cycle 4`、`--sample_diffusion.N_step 20`；
  列表参数逗号分隔 `--seeds 101,102`；布尔用小写 `true/false`
- **精度选择（2026-09-17 实测 A/B，VNAR+MC4R 378-token 复合体, RTX 4090）**：
  生产批量推理**用 `--dtype bf16`**（官方 CLI 参数，默认 fp32 需显式开启）。
  同 seed 下 bf16 vs fp32：全局全原子 RMSD 仅 0.352 Å（链内 0.17/0.39 Å），ΔipTM=0.003；
  而 fp32 换 seed 的采样噪声为 16.1 Å / ΔipTM=0.043 —— **精度偏移比采样噪声小 46 倍，可忽略**。
  收益：前向 47.4s→29.4s（**1.62x 加速**），显存峰值 8.28→7.90 GB（省 ~5%；短体系省得少，
  权重仍 fp32 驻留，O(N²) 激活随序列变长占比升高，长体系收益更大）。
  fp16/fp8 **不支持**（`INFERENCE_DTYPE_CHOICES=("bf16","fp32")`）；CC 7.x 显卡会强制回退 fp32
- **输出布局**：`<out>/<job_name>/seed_<seed>/predictions/` 下
  `*_sample_0.cif` + `*_summary_confidence_sample_0.json`（plddt/gpde/ptm/iptm/chain_*/ranking_score/has_clash）+ `*_full_data_*.json`
- 资产/权重：`$OPENDDE_ROOT_DIR`（checkpoint 在其下 `checkpoint/`）
- **远端服务器部署（2026-09-18 实证，CentOS 7 + 8×3090, user@<REMOTE_HOST>）**：
  - 原生安装被 **glibc 2.17** 硬阻断（torch 2.7.1 只发 manylinux_2_28 轮子；conda-forge 的 libcudss/libcusolver 亦要求 `__glibc >=2.28`）→ 唯一路径是容器
  - **自建镜像**（官方 `aurekaresearch/opendde:v1` 在国内镜像站均不在白名单拉不到）：
    `nvidia/cuda:12.6.3-runtime-ubuntu24.04` 底座 + `pip install opendde[gpu]==1.1.1`（容器内 PyPI 快）→ 8.65GB
  - **驱动 550 (CUDA 12.4) 跑 CUDA 12.6 镜像**需 `-e NVIDIA_DISABLE_REQUIRE=1`（官方逃生门；
    torch cu126 轮子自带全套 CUDA 运行时库，实际只要求驱动 ≥525）
  - CentOS 7 已 EOL：yum base 源 404 须切 tuna `centos-vault/7.9.2009`；tuna 的 docker-ce.repo 实际指向官方站须改写 baseurl；nvidia repo 关 `repo_gpgcheck`
  - 运行时资产 3.1GB：checkpoint 从 hf-mirror 直下（`huggingface.co/aurekaresearch/OpenDDE/resolve/<revision>/...`，远端可达 2.4MB/s+）；common/ 4 文件同源（**不是 S3**，S3 直链 403）；SHA-256 对 `opendde/config/dependency_url.py` 的 ManagedAsset manifest 校验
  - 标准命令：`docker run --rm --gpus all --shm-size=4g -e OPENDDE_ROOT_DIR=/opendde_data -v <资产>:/opendde_data -v <out>:/output opendde:local2 opendde pred ...`
  - ⚠️ **GPU 注入三坑（2026-09-18 远端 3090 实踩，逐个排查才能全通）**：
    1. `--runtime nvidia` + `-e NVIDIA_VISIBLE_DEVICES=<idx|UUID>` 会注入设备但**不挂驱动用户态库**到预期路径——
       底座镜像自带的 compat 库 `/usr/local/cuda-12.6/compat/libcuda.so.560` 在 ldconfig 里排在宿主库前面，
       torch 拾取 compat 库 → GeForce 报 `Error 804: forward compatibility was attempted on non supported HW`
       （compat 仅支持数据中心卡）。`device_count()=1 但 is_available()=False` 是典型信号（NVML 路径能见卡、CUDA init 失败）
    2. **修复 = `--gpus "device=<UUID>"` + `-e LD_LIBRARY_PATH=/usr/lib/x86_64-linux-gnu:...`**
       （LD_LIBRARY_PATH 优先于 ldconfig 缓存，强制 dlopen 拾取宿主 libcuda 550）。
       `--runtime nvidia` 路径修不动，别再试。
       **变体（2026-09-21 主机B 实踩）**: 若注入目录里**同时**存在宿主 libcuda.so.550 与
       compat 副本 libcuda.so.560（两版本同目录），LD_LIBRARY_PATH 无法消歧 →
       **`-e LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libcuda.so.550.135` 钉死具体库**。
       新机判别法: 容器内 `find / -name "libcuda.so*"` 看注入目录里有几个版本
    3. runtime 底座**缺 gcc/g++/python3-dev** → Triton JIT 编译 `Failed to find C compiler` → 补装后又有
       Python.h 缺失编译失败 → 必须 `apt-get install gcc g++ python3-dev` 后 `docker commit` 成补丁镜像。
       诊断口诀：**先看 `output/ERR/{job}.txt`**；log 里 "Seed X completed in 2.1s" 全是秒失败假象
       （真实速率 399-token 复合体 3090 bf16 ≈ 54s/seed，首轮含 Triton 编译 ~2.5min）
  - 冒烟基准：9aa `--dtype bf16 --step 200 --cycle 10` 单样本 44.8s，plddt 93.1, has_clash=0
    ⚠️ 事后复盘：该冒烟实际可能跑在 CPU 上（9aa 太小未暴露 804），**冒烟必须用真实尺寸复合体并先验证 `torch.cuda.is_available()=True`**
- 输入 JSON 格式见 `docs/infer_json_format.md`（job list, entities: proteinChain/dnaSequence/rnaSequence/ligand/ion + covalent_bonds）；
  PDB/CIF → 输入 json 用官方子命令 `opendde json -i <cif> -o <dir>`（实测可用，转换后自行补 `modelSeeds`）
- **MSA 语义（源码 `runner/msa_search.py` 实证）**：`--use_msa true` 时 `need_msa_search` 只要发现**任一
  proteinChain 缺 pairedMsaPath/unpairedMsaPath（或路径不存在）→ `update_seq_msa` 把该 job 全部链的 MSA
  推翻重搜**（走 ColabFold 协议 MMseqs2 服务，连带把已提供路径的链一起重搜）。**空 MSA 链（如设计 binder）
  必须给 query-only a3m（深度 1，`>query\n{seq}`，msa_service_client 认可为合法 self MSA）**，
  使所有链路径齐备 → 日志出现 `do not need to update msa result, so return itself` 即静态使用成功
  （featurization 日志 `N_msa` 应等于受体 MSA 深度）。链 `id` 必须 **list[str] 且 len(id)==count**
  （`json_to_feature.build_full_atom_array` 校验），AF3 的字符串 id "A" 要包成 ["A"]
- **featurizer 字段兼容**：`opendde/data/msa/msa_featurizer.py` 同时支持内嵌 `unpairedMsa`（AF3 同名字段）与
  `unpairedMsaPath`；summary 字段 iptm/ptm/ranking_score/chain_pair_iptm 与 AF3 同名可直接复用管线
  （has_clash 是 bool，disorder≈AF3 fraction_disordered）
- 运行时安全项：`LAYERNORM_TYPE=torch` 默认；triangle kernel `auto/cuequivariance/torch` 保留 torch 回退
- 多卡：⚠️ 与 AF3 相同的"按卡分进程"模式可行，具体并发参数以 `docs/` inference 文档为准（未在本机固化验证）
- ⚠️ **部署坑（2026-09-17 实踩）**：本机 agent 沙箱的**后台执行会丢失 GPU 设备访问**，
  torch 静默回退 CPU——症状：进程 3700% CPU、`nvidia-smi` 无该进程、输出目录只有空 `ERR/`、跑数小时不出结果。
  **规避**：长推理任务用前台快返回方式拉起（`nohup ... > log 2>&1 & echo $!`），子进程继承前台环境的 GPU 访问；
  启动 30s 后用 `nvidia-smi --query-compute-apps=pid,used_memory` 验证进程已上 GPU，不在 GPU 上立即杀掉重来

## 5. 大规模结果分析：双轴四象限管线

主脚本 `<WORKSPACE_ROOT>/scripts/af3_dualaxis_postprocess.py`（配套 `build_region_cache.py`、`validate_epitope_side.py`）。**⚠️ 2026-11-05 迁移：主引擎改 Mol-1，脚本需加 `mol` 布局适配（待办）；判据体系中 AF3 标度绝对值对 Mol-1 失效，标 [待校准]**。

### 5.1 标准模式（无目标 epitope）

```bash
python3 af3_dualaxis_postprocess.py --target mc4r \
  --out-root <预测输出根> --input-dir <输入json目录> \
  --out <结果目录> --layout {mol,boltzgen,odesign,aneo100s,opendde} --workers 8
```

五种布局对应输入目录命名约定：
- **`mol`（Mol-1，2026-11-05 起主引擎）**：`{out_root}/{job}/seed_<s>/predictions/{job}_sample_<k>.cif + {job}_summary_confidence_sample_<k>.json`（seed 下划线 + predictions 子层、summary 复数带 sample 后缀）⚠️ 脚本适配待做（见 handoff-Mol-1.md）
- `boltzgen`：`{out_root}/boltzgen_{target}_boltzgen_{target}_{N}_100seed/seed-*_sample-*/`
- `odesign`：`{out_root}/{target}/{target}_odesign_{N}/seed-*_sample-*/`
- `aneo100s`：`{out_root}/{target}_100s_c{NNNN}/seed-{s}_sample-{k}/`——**seed 级文件名无前缀**
  （`model.cif`/`summary_confidences.json`），glob 用 `*summary_confidences.json` 兼容。
  ⚠️ 远端 AF3 输出顶层候选目录还有巨型 `{cand}_confidences.json`（全 PAE 矩阵，~1.4MB/候选×100 seeds≈21GB/151候选），
  瘦身传输时排除之，只取 seed 级 cif+summary 与顶层 `*_summary_confidences.json`（151 候选 28GB→3.9GB）
- `opendde`：`{out_root}/{name}/seed_{seed}/predictions/{name}_sample_0.cif + {name}_summary_confidence_sample_0.json`
  （seed 目录用下划线、summary 单数 confidence、cif 带任务名前缀——三处都和 AF3 不同）；
  输入 json 是 job list（转换脚本 `af3_to_opendde_json.py` 产出，binder 空 MSA 链自动生成 query-only a3m），
  后处理已适配双格式（list→proteinChain，dict→protein）
- **双引擎交叉比较**：`<WORKSPACE_ROOT>/scripts/cross_compare_af3_opendde.py`（⚠️ 迁移后 = Mol-1 结果目录 vs OD 结果目录）
  `--af3-dir <Mol-1结果目录> --od-dir <OpenDDE结果目录> --targets mc2r,mc4r --out <比较目录>`
  ——L1 seed 级配对 ipTM（两引擎同 seeds）+ L2 候选级 iptm_max/posdom_lb 相关性与 rank 漂移 + L3 象限交叉表 + 引擎分歧清单；自比较（两 dir 相同）必须输出全对角线 ρ=1.0 作管线自检。⚠️ samples/units/summary 三表 candidate 列格式不一（`mc2r_0056`/`0056`/`mc2r_100s_c0056`），脚本内已按 `{target}_{NNNN}` 归一化；Mol-1 布局需同样适配。**背景（2026-11-04 三方实测）**: r(Mol-1,AF3)=-0.21、r(Mol-1,OD)=+0.32、r(OD,AF3)≈0——跨引擎绝对 ipTM 不可比，交叉层只用相关性/rank/象限（相对量）

判据体系（实证校准；**[待校准] 项为 AF3 标度，Mol-1 迁移后须用首批候选库分布+已知对照重定**）：
- **统一聚类池** = ipTM≥0.40（观察带下限）**[待校准——Mol-1 实测 ipTM 均值偏低 ~0.28，沿用会把池掏空]** 且立体化学合格（min_dist≥1.5Å 硬剔沿用）的全部样本
  （姿态指纹是几何量与 ipTM 无关，勿按高置信先拆分支——会导致 B 类证据被静默丢弃）
- **聚类单元 = seed 级**：同 seed 多 sample 共享扩散噪声起点不独立，每 seed 取 ranking_score 最优者（Mol-1 sample 已降为 1，单元天然=seed）
- **姿态聚类**：site 指纹=受体界面残基集（重原子≤4.5Å）、pose 指纹=(binder,受体)接触对集；
  Jaccard 距离层次聚类（average linkage, 阈值 0.5）——**几何量，引擎无关，原样保留**
- **双轴**：轴一 = 主导簇占比的 Wilson 95% 下界 ≥0.5 判收敛（小样本自动降级：2/2→lb 0.34 不达标）——**保留**；
  轴二 = 主导簇内 ipTM≥0.65 单元占比 ≥0.5 判高置信 **[待校准——0.65 为 AF3 标度]**
- **四象限**：A=收敛且高置信(可用) / B=分散 / C=收敛但置信不足(序列优化对象) / D=池空
- **[待校准] 校准路径**：**按 S0.0 靶点校准面板执行**（protein-design-workflow §7.6，每换靶点/引擎/协议必做，~1-1.5h：阳性+阴性对照+候选库背景快照 → 本靶点阈值表）；C 类（收敛但置信不足→序列优化）对轴二门最敏感，校准前先出无门版报告再补门

### 5.2 targeted 模式（已知目标 epitope，`--epitope`）

```bash
python3 af3_dualaxis_postprocess.py --target mc2r \
  --out-root ... --input-dir ... --out ... --epitope ortho --workers 8
```

- E 集合规格：`ortho`（正构口袋）/ `accessible`（全胞外）/ 缓存段名（Extracellular/TM3…）/
  `u:a-b`（UniProt 区段自动映射构建体）/ `c:a-b`，逗号组合
- **先过滤后聚类**（filter-then-cluster）：每样本 gate **v2 = (epi_n=|R∩E|≥3 且 epi_frac=|R∩E|/|R|≥0.5) 或 (epi_n ≥ ceil(0.84·|E|))**——第二支为深插入逃生支
  （epi_recall 仅注记）；v1 纯 frac 门对深插姿态有足迹稀释偏见：宽骨架（VHH ~2500 Å²）塞入漏斗时非口袋接触随深度涨而分子|E|固定 → frac 天然贴 0.5；MC4R |E|=19 逃生阈 16、MC2R |E|=37 阈 32；实证 19/19 全覆盖样本 frac 仅 0.475 被 v1 误杀（gate v2 后 mc4r_3893 升双引擎 A）。过滤后池变小 → Wilson 下界自动惩罚小样本
- D 类拆分 `d_reason`：no_pool=池空 / no_epitope=有样本但无一覆盖目标 epitope
- `dom_epi_frac` 列 = 主导簇内过 gate 单元占比（标准模式下防"收敛在别处+少数打 epitope"被误读）

### 5.3 必备坑清单（每条都真踩过）

| 坑 | 教训 |
|---|---|
| **胞内假象** | AF3 无膜环境：GPCR 靶点高分样本可全打在 G 蛋白（胞内）位点。必须做膜侧几何判定（TM 段 PCA 法向 + 天然配体定胞外方向 + Kabsch 叠合投影 binder 质心，`validate_epitope_side.py`）；若普遍出现，要在**输入端**加环境约束重跑，而非只改后处理 |
| UniProt ID | MC4R=P32245 勿用 P33032(=MC5R)；拓扑标签用官方 `Topological domain`，勿按 TM 序号自推（ECL/ICL 会标反）；构建体非连续时须全局比对映射（`build_region_cache.py`） |
| 链序 | AF3 输出 A=binder、B=receptor（与序列长度无关，已实测）；⚠️ Mol-1 链序待实证（迁移后首批验证，见 §2.4） |
| clash 判据 | <2.5Å 对 AF3 无区分度（无物理弛豫）；只硬剔 <1.5Å |
| 聚类分支 | 勿按 ipTM 0.65 先拆互斥分支再聚类（B/C 证据错位）；用统一池+双轴解耦 |
| 输出目录 | rep_poses 按靶分子子目录（两靶共用 --out 时防互删） |
| Kabsch | 行向量约定 `M=U@D@Vt`, `t=qc-pc@M`（P@M+t≈Q）；实现后必须用受控测试验证残差 ~1e-14。**最低限度自检：同一文件对比 RMSD 必须为 0**（2026-09-17 实踩：diff 里重复加质心 yc，自检竟得 2.2 Å，排错半天；无自检的 RMSD 数字不可信） |
| **OD rep 姿态必须拉回本地实体** | OD 与 AF3 结构不同，交叉核验/效能分析需双引擎姿态；所有 OD 选出的 rep cif 一律 tar 流式拉回（远端打包→本地解压，软链目标 <REMOTE_DATA_ROOT> 本机同路径落实体；主机A 走 `-p <REMOTE_PORT>`+`<DEPLOY_KEY_PATH>`，主机B 同 key 直连（真实地址见本地 handoff）），交付前 `ls -L` 验证（2026-10-15 用户规则，一次性清零 361 断链） |
| **BW/残基编号身份校验** | 跨编号体系取残基（构建体 vs UniProt vs BW）时**必须校验氨基酸身份**：同号残基常是不同残基（实测构建体147=ILE 被 UniProt R147 误用、构建体258=GLU 被当 W258，S1 微开关整表作废教训）；正确做法 = c2u 映射候选 + `get_resname()==期望值` 双重校验，都不符返回 None（region_cache 的 c2u 是桥接权威） |
| **CDR3 范围界定（⚠️ 用户长期规则）** | CDR3 边界必须**双法互检**：①锚定法——FR3 保守锚 YYC(A) 类起、FR4 锚 (W)G(GGG)/EGGG 类前止（VNAR 常见 YSCAQ/YYCAR 起、WGQ/WGE 前止）；②ANARCII 法——`<HOME>/anaconda3/bin/anarcii -t vnar`（transformer, v2.0.5, 本地 base env），IMGT 编号下 **CDR3 = 105–117**（含 111.x/112.x 插入码），118 起 FR4。Python API：`Anarcii(seq_type="vnar").number([seq])` 返回 dict（键 'Sequence 1'，含 numbering/score/chain_type），**方法名是 `number` 不是 `run`**；无 GPU 加 `-c/--cpu`；两法不一致以 ANARCII 为准并人工核对锚点。勿用传统 ANARCI（HMM 无鲨鱼 germline，识别不了 VNAR） |
| **引擎实测速率（VNAR-MC4R 二元）** | AF3 ~8.5s/seed vs Mol-1 ~45s/seed（置信头 <2560 token 强制 FP32）——"Mol-1 比 AF3 快"在本体系**不成立**；Mol-1 cycle20→10 结果差 0.08 > 待检效应，**不可为提速改循环数**；本地 AF3 fork 必须显式 `modelSeeds`（`--num_seeds` 随机 seed 破坏配对对齐） |
| **判活勿用 pgrep -f** | 自匹配当前 shell（战役内四次踩）；可靠法 = 遍历 `/proc/*/exe` 按可执行路径精确识别 + `nvidia-smi --query-compute-apps` 过滤 |
| **超长 CDR3 分段严审** | 骆驼 VHH 超长 CDR3（如 38aa=canonical + IMGT 111/112 插入 27aa）新颖性实质在插入段：合规审查拆 canonical(105-110+113-117) 与插入段(111/112) 三路比对（canon vs 库全段 / 插入段 vs 库全段 / 插入段 vs 库插入段）——整段比对会因 canonical 基部保守而虚高（GLP1R 74% 假象，分段后 0 出局实证） |
| **gate 阈值同分布校准** | 跨几何/跨靶移植绝对阈必翻车：Jaccard 阈（TNFR1 0.5）对宽接触 vs 宽共识不可能达成（GLP1R 59-2 自身仅 0.07）→ 一律**同分布校准**（参照自身分布 P25）；深度阈先看参照带再设（rel_depth 0.7 初版误杀 99，ECD 顶正常带 1.07-1.69）；gate 数据缺失时注记剔除，勿用替代口径硬凑（GLP1R 11-24 三条纠偏实证） |
| **二值读数单 seed 误判** | ipSAE/姿态"解体 vs 形成"型读数单 seed 采样噪声大：GLP1R AF3 1-seed 12 条零读数 → 5-seeds 挽回 8 条（冠军 2979 0→0.4852）——终选级读数必须多 seed（≥5）取 max 口径 |
| **退出码 0 假成功** | 断电/换内核后 Mol-1 Fast LayerNorm CUDA 扩展失效：崩溃但**退出码 0 骗过完成 flag**——判完成必须看产出物（cif/summary 实数），退出码不作依据；修复 `LAYERNORM_TYPE=torch`（错误信息自带解法）（内核 149 实证） |
| **实验室版 AF3 输出布局** | 非官方 fold_* 命名：目录带时间戳且"无时间戳 vs 有时间戳"字典序不可靠（按 sample 数最多取）；`*_confidences.json` glob 会双匹配 summary 版且顺序不保证；ipsae.py 解析前 open 输出文件 → 崩溃留空壳 txt，**不能用 txt 存在性跳过重算** |
| **pkill -f 自匹配** | 远端 pkill pattern 与当前 ssh 命令行文本重合 = 会话自杀（自身命令行含该串）——改按精确 PID kill |
| **总量验收禁令** | `find\|wc -l` 出数 ≠ 在跑 ≠ 跑完：必须执行期防线 E1 矩阵对账（应跑×实跑）+ E2 归属核验（GLP1R 邻项目 3,575 cif 误读实证） |
| **让路无回执** | 移交无回执 = 未移交（102 卡 348 job 滞留两天实证）；状态快照（"就绪未启动"）保鲜期 ≤1 巡检周期，超时必重验 |


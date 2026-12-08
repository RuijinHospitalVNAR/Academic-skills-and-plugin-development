"""pdd_core — 蛋白质药物设计插件的通用核心。

设计约束（用户 2026-12-07 定稿）:
  * 核心不含任何场景特定值（靶点、序列、阈值、路径、引擎参数一律来自 scenario.yaml）
  * 新场景接入 = 新增 scenarios/<id>/ 目录，不改核心代码
  * 场景特定业务逻辑通过 plugins.metrics_module 挂载，不进核心

子模块:
  schema         场景配置校验（JSON Schema draft-07 子集）
  paths          <PLACEHOLDER> 解析
  seqio          FASTA / A3M 读写
  scenario       场景加载与语义校验
  engine_inputs  引擎输入构造（mol / opendde / alphafold3；任意链数）
  results        引擎结果解析（布局与读数键名适配）
  calibration    S0.0 靶点校准面板（阈值推导）
  labeling       用阈值表给结果打标签
  geometry       几何硬门（接触 / 埋藏面积 / 表位一致性 / 漂移 / 穿插 / 叠合 RMSD）
  pool           生成结果候选池（谱系去重）
  report         markdown 报告
  plugins        场景特定模块加载
  cli            命令行入口
"""

__version__ = "1.0.0"

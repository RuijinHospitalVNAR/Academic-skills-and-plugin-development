# 插件架构与案例设计流程图

> 本文件的图是 Mermaid 源，GitHub / IDE 的 Markdown 预览可直接渲染；`viz/` 下是对应的 PNG 与 SVG
>（汇报 / 文档插图用；由 Mermaid 渲染导出，内容与下面的源一致）。

| 图 | 用途 | 文件 |
|---|---|---|
| 插件整体架构 | 分层：通用核心与场景配置彻底解耦；新场景只新增配置、不改核心。 | [`viz/plugin-architecture.png`](viz/plugin-architecture.png) · [`viz/plugin-architecture.svg`](viz/plugin-architecture.svg) |
| 插件技能全景（思维导图） | 48 项技能 + 3 个场景案例，按职能分 7 支。 | [`viz/plugin-mindmap.png`](viz/plugin-mindmap.png) · [`viz/plugin-mindmap.svg`](viz/plugin-mindmap.svg) |
| 通用设计流程与数据流（S0–S4） | 校准、调度、缓存复用、两份清单、打标与几何门如何衔接。 | [`viz/pipeline-s0-s4.png`](viz/pipeline-s0-s4.png) · [`viz/pipeline-s0-s4.svg`](viz/pipeline-s0-s4.svg) |
| 筛选与判定逻辑 | label 的双轴降级规则与 geometry 的四态判定。 | [`viz/screening-logic.png`](viz/screening-logic.png) · [`viz/screening-logic.svg`](viz/screening-logic.svg) |
| 案例流程：MC4R × VNAR | de novo binder 设计 + Gs 三元效价读数；ipSAE 第二轴在 OD 二元结果上启用。 | [`viz/scenario-mc4r-vnar.png`](viz/scenario-mc4r-vnar.png) · [`viz/scenario-mc4r-vnar.svg`](viz/scenario-mc4r-vnar.svg) |
| 案例流程：GLP-1R × VHH | 专利代表序列复核与跨引擎比较。 | [`viz/scenario-glp1r-vhh.png`](viz/scenario-glp1r-vhh.png) · [`viz/scenario-glp1r-vhh.svg`](viz/scenario-glp1r-vhh.svg) |
| 案例流程：TNFR1 × VHH | 亲和力成熟：五引擎文库 + 级联漏斗 + 融合排名。 | [`viz/scenario-tnfr1-vhh.png`](viz/scenario-tnfr1-vhh.png) · [`viz/scenario-tnfr1-vhh.svg`](viz/scenario-tnfr1-vhh.svg) |

## 插件整体架构

分层：通用核心与场景配置彻底解耦；新场景只新增配置、不改核心。

![插件整体架构](viz/plugin-architecture.png)

```mermaid
flowchart TB
  subgraph USER["使用者"]
    U["科研用户 / Agent"]
  end
  subgraph ENTRY["入口层"]
    direction LR
    SKILL["protein-design-workflow 技能<br/>SKILL.md：通用规则 + 边界铁律"]
    CLI["core/pdd.py 命令行<br/>validate · build-controls · calibrate · schedule · cache<br/>label · geometry · pool · show · selftest"]
  end
  subgraph CORE["通用核心 core/pdd_core（场景无关；selftest 11 组 + GitHub Actions）"]
    direction LR
    C1["配置与输入<br/>scenario · schema<br/>engine_inputs · identity"]
    C2["调度与缓存<br/>scheduling<br/>去重 · 复用 · 按需补种子"]
    C3["校准与阈值<br/>calibration<br/>对照 + 背景 → 有状态的阈值表"]
    C4["筛选与判定<br/>labeling（ipTM + ipSAE 双轴）<br/>geometry（几何硬门）· ipsae（官方脚本封装）"]
    C5["生成与交付<br/>pool（谱系去重）<br/>report"]
  end
  subgraph SCEN["场景配置层 scenarios（唯一的差异化来源）"]
    direction LR
    S1["mc4r-vnar<br/>de novo binder + Gs 三元"]
    S2["glp1r-vhh<br/>专利代表序列复核 + 双引擎"]
    S3["tnfr1-vhh<br/>亲和力成熟级联"]
  end
  subgraph EXT["外部资产与引擎（场景自己跑；序列 / MSA / 结构不入公开仓库）"]
    direction LR
    E1["结构预测引擎<br/>Mol-1 · OpenDDE · AlphaFold3"]
    E2["生成与能量<br/>RFD4 · LigandMPNN · PyRosetta · MM-GBSA"]
  end
  subgraph CHAIN["科研全链路技能（48 项技能中的其余 43 项）"]
    direction LR
    K1["文献与知识"]
    K2["实验设计与统计"]
    K3["写作 · 审稿 · 专利"]
    K4["图表 · 演示 · 教学"]
    K5["项目 · 技能 · 质量管理"]
    K1 ~~~ K2 ~~~ K3 ~~~ K4 ~~~ K5
  end
  U --> SKILL --> CLI
  SCEN -. "scenario.yaml：靶点 / 骨架 / 引擎 / 协议 / 门值 / 判据" .-> CLI
  CLI --> CORE
  CORE <-->|"生成输入 / 解析结果"| EXT
  CORE ==>|"候选 · 标签 · 几何报告 · 候选池"| CHAIN
```

## 插件技能全景（思维导图）

48 项技能 + 3 个场景案例，按职能分 7 支。

![插件技能全景（思维导图）](viz/plugin-mindmap.png)

```mermaid
mindmap
  root(("protein-drug-design 插件<br/>v0.9.12 · 48 项技能"))
    设计主线
      protein-design-workflow
        core["core 通用核心（场景无关）"]
        scenarios["scenarios<br/>场景配置"]
        gates["阈值 · 双轴打标 · 几何硬门"]
      structure-prediction-analysis
      affinity-maturation
      seq-struct-analysis
      md-simulation-workflow
    场景案例
      MC4R["MC4R × VNAR<br/>de novo + 三元"]
      GLP1R["GLP-1R × VHH<br/>专利复核·双引擎"]
      TNFR1["TNFR1 × VHH<br/>亲和力成熟"]
    文献与知识
      scispark
      sci-employee-deep-research
      nature-academic-search
      nature-literature-pipeline
      nature-downloader
      nature-reader
      nature-paper-card
      giiisp-paper-search-apis
    构思·实验·统计
      research-baseline-builder
      experiment-design
      statistical-analysis
      nature-statistics
    写作·审稿·专利
      academic-writing
      nature-writing
      nature-polishing
      scientific-humanization
      nature-proposal-writer
      nature-reviewer
      nature-response
      thesis-audit-reviewer
      nature-citation
      nature-ref-verifier
      papercheck
      nature-paper-to-patent
      nature-data
      nature-shared
    图表·演示·教学
      bizard
      nature-figure
      giiisp-scientific-image-generation
      nature-image2ppt
      nature-paper2ppt
      visual-deck-builder
      manim-agent
      practical-course-producer
      nature-experiment-log
    项目·技能·质量
      skill-manager
      skill-criticagent
      mcp-criticagent
      find-science-skills
      periodic-review
      project-viz
      research-dream
      cognitive-profile
```

## 通用设计流程与数据流（S0–S4）

校准、调度、缓存复用、两份清单、打标与几何门如何衔接。

![通用设计流程与数据流（S0–S4）](viz/pipeline-s0-s4.png)

```mermaid
flowchart TB
  G["S0 生成<br/>boltzgen / AnewOmni / RFD4 / 突变文库（场景脚本）"]:::scene --> P["pool 候选池<br/>谱系去重 → Mol-1 / OD 输入"]:::core
  subgraph CAL["S0.0 靶点校准（跑与定线解耦）"]
    direction LR
    BC["build-controls<br/>阳性 + 阴性对照输入"]:::core --> ENG1["跑引擎"]:::scene --> CALB["calibrate<br/>对照 + 背景分位 → 阈值表"]:::core
    CALB --> ACC{"写回场景 gates<br/>= 接受门值？"}
    ACC -- "是（source=s00）" --> GATES["gates.s05 / s1<br/>正式门"]
    ACC -- "否" --> PROV["派生表<br/>只作探索性打标 · 不驱动补种子"]
  end
  P --> SCH["schedule（首轮）<br/>同序列去重 · 首轮 1 seed"]:::core
  GATES -.-> SCH
  SCH --> RUN["跑引擎<br/>（场景运行器；GPU 只用 4 / 5 卡）"]:::scene
  RUN --> CACHE["cache --requests<br/>输入指纹 ↔ 结果登记"]:::core
  CACHE --> SCH2["schedule --cache<br/>近门 / 晋级候选按需补种子"]:::core
  SCH2 -- "requests.jsonl：仅新提交（派单 + 登记）" --> RUN
  SCH2 -- "evaluation.jsonl：已复用 + 新提交" --> LBL
  LBL["label 打标<br/>候选 × 输入版本 · seed 为统计单位<br/>ipTM 轴 + ipSAE 轴（可选）· 任一轴越线即降级<br/>DROP / REVIEW / PASS / PENDING / INCOMPLETE"]:::core
  RUN --> GEO["geometry 几何硬门<br/>接触 · 埋藏面积 · 表位一致性 · 口袋漂离 · 穿插 · RMSD · min_ipsae<br/>PASS / FAIL / PENDING / INCOMPLETE"]:::core
  LBL --> POOL["S1 入池信号 s1_in_pool<br/>（仅可判定的行）"]:::core
  GEO --> S1["S1 精筛<br/>Mol-1 + OD / AF3 多 seed 双轴"]:::core
  POOL --> S1
  S1 --> S3["S3 三元效价（GPCR 场景）<br/>binder + 受体 + G 蛋白"]:::core
  S3 --> S4["S4 能量与交接<br/>MM-GBSA / Rosetta dG · 候选清单"]:::scene

  classDef core fill:#e8f0fe,stroke:#4285f4,color:#111111
  classDef scene fill:#fff2cc,stroke:#e0a800,color:#111111
  classDef off fill:#fad2cf,stroke:#c5221f,color:#111111,stroke-dasharray: 5 4
  classDef fuse fill:#f1f3f4,stroke:#9aa0a6,color:#111111,stroke-dasharray: 5 4
```

## 筛选与判定逻辑

label 的双轴降级规则与 geometry 的四态判定。

![筛选与判定逻辑](viz/screening-logic.png)

```mermaid
flowchart TB
  subgraph IN["输入"]
    direction LR
    R["引擎 summary<br/>ipTM · chain_pair_iptm"]
    FD["full_data PAE<br/>（引擎输出了才有）"]
    CIF["结构 CIF"]
    EV["evaluation.jsonl<br/>预期 seed 集合 + 已登记的历史结果"]
  end
  subgraph LBL["label：候选 × 输入版本（seed 为统计单位）"]
    direction TB
    AGG["同 seed 取中位 → 对 seed 取中位"]
    AX1["ipTM 轴<br/>DROP / REVIEW / PASS"]
    AX2["ipSAE 轴（可选第二轴）<br/>官方 ipsae.py · PAE 10 / 距离 10<br/>max 双向取大 或 asym（binder→target）"]
    WORSE["取两轴中较差者<br/>= 任一轴越线即降级"]
    ST{"结果齐全？"}
    PEND["PENDING<br/>多 seed 只回一部分：不下结论"]
    INC["INCOMPLETE<br/>无结果 / 读数非有限 /<br/>启用 ipSAE 却无一份可算读数"]
    OUT["s05 · s05_iptm · ipsae<br/>median_iptm · median_ipsae"]
  end
  subgraph GEO["geometry：每个样本四态"]
    direction TB
    CR["接触数 · 埋藏面积 · 表位 Jaccard · 口袋漂离<br/>对照 RMSD · 接触复现 · 穿插 · min_ipsae（可选）"]
    GP{"任一启用判据不满足？"}
    GF["FAIL"]
    GM["INCOMPLETE<br/>无 FAIL 但缺必需读数<br/>（缺 PAE / 缺本样本 CIF / 解析失败）"]
    GOK["PASS"]
    GC["候选级：通过率以全部样本为分母<br/>排了多 seed 但补跑未齐 → PENDING"]
  end
  EV --> AGG
  R --> AX1 --> WORSE
  FD --> AX2 --> WORSE
  WORSE --> ST
  ST -- "缺 seed 文件（多 seed）" --> PEND
  ST -- "可判定" --> OUT
  INC --> OUT
  CIF --> CR --> GP
  FD --> CR
  GP -- "是" --> GF --> GC
  GP -- "否，读数齐" --> GOK --> GC
  GP -- "否，缺读数" --> GM --> GC
```

## 案例流程：MC4R × VNAR

de novo binder 设计 + Gs 三元效价读数；ipSAE 第二轴在 OD 二元结果上启用。

![案例流程：MC4R × VNAR](viz/scenario-mc4r-vnar.png)

```mermaid
flowchart TB
  A0["S0 生成<br/>boltzgen / AnewOmni / RFD4 beam search（场景脚本）"]:::scene
  A0 --> A1["S0.0 靶点校准<br/>build-controls：阳性 pN162 + 2 个阴性对照<br/>calibrate：对照 + 4 个背景层 → 门值"]:::core
  A1 --> A2["S0.5 Mol-1 5s×1 triage<br/>schedule 首轮 1 seed → cache → 近门 / 晋级补至 5<br/>label：弃置 0.501 / 复核 0.682"]:::core
  A2 --> A3["S0.8 RFD4 partial diffusion 精修<br/>（定稿位置：S0.5 之后、S1 之前；试点未做）"]:::scene
  A3 --> A4["pool：RFD4 生成结果 → 谱系去重 → Mol-1 / OD 输入"]:::core
  A4 --> A5["S1 精筛：Mol-1 + OpenDDE 各 100s×1 双轴<br/>pool_floor 0.441 · 轴二高置信 0.725<br/>OD 二元：ipSAE 第二轴（任一轴越线即降级）<br/>弃置 0.150 / 复核 0.453；Mol-1 无 PAE → 只报告"]:::core
  A5 --> A6["geometry 几何硬门<br/>口袋漂离 ≤ 15 Å · 对照 RMSD ≤ 4 Å · 接触复现 ≥ 0.5<br/>穿插只报告；接触数 / 埋藏面积 / 表位一致性待标定<br/>ipSAE 每样本只报告（min_ipsae 未标定）"]:::core
  A6 --> A7["S2 sanity"]:::scene
  A7 --> A8["S3 三元效价：binder + 受体 + Gα/Gβ/Gγ<br/>Mol-1 50s×1 · OD 正交 20s×1<br/>ipSAE 只报告（三元未设门）"]:::core
  A8 --> A9["S4 能量与交接<br/>dG > +20 REU 只 flag 不排序"]:::scene
  F["AlphaFold3 = 保险丝<br/>双引擎同判 A 但实验阴性时触发"]:::fuse -.-> A5

  classDef core fill:#e8f0fe,stroke:#4285f4,color:#111111
  classDef scene fill:#fff2cc,stroke:#e0a800,color:#111111
  classDef off fill:#fad2cf,stroke:#c5221f,color:#111111,stroke-dasharray: 5 4
  classDef fuse fill:#f1f3f4,stroke:#9aa0a6,color:#111111,stroke-dasharray: 5 4
```

## 案例流程：GLP-1R × VHH

专利代表序列复核与跨引擎比较。

![案例流程：GLP-1R × VHH](viz/scenario-glp1r-vhh.png)

```mermaid
flowchart TB
  B0["专利 Twist WO2020176678A1<br/>329 条 VHH → 49 条代表（场景脚本）"]:::scene
  B0 --> B1["S0.0 对照面板<br/>Mol-1 5 seeds：2 阳性（Fab / 肽）+ 1 阴性<br/>AF3 100 seeds 同面板 · calibrate 分位表（未接受）"]:::core
  B1 --> B2["S0.5 Mol-1 5s×1 分诊<br/>schedule 首轮 1 seed · 无近门 / 晋级规则<br/>label --allow-unaccepted：仅探索性"]:::core
  B2 --> B3["S1 精筛"]:::scene
  B3 --> B3a["Mol-1 100s×1 主力<br/>（s1 随机 seed 协议：核心不排期，场景分片脚本跑）"]:::scene
  B3 --> B3b["AF3 100s×1 复核 / 双轴对照<br/>AF3 10s 快扫作姿态多样性补充"]:::core
  B3a --> B4["ipSAE 报告（asym：binder→受体）<br/>+ 表位定位：52 个正构口袋残基 + 膜侧几何"]:::core
  B3b --> B4
  B4 --> B5["结论：组装 / 姿态读数 + 跨引擎比较<br/>功能结论（激动 / 拮抗）由实验读数支持"]:::scene
  OD["OpenDDE：降级为漂移注记<br/>判别力倒挂：真激动剂 0.692 < 弱参照 0.906"]:::off -.-> B3a

  classDef core fill:#e8f0fe,stroke:#4285f4,color:#111111
  classDef scene fill:#fff2cc,stroke:#e0a800,color:#111111
  classDef off fill:#fad2cf,stroke:#c5221f,color:#111111,stroke-dasharray: 5 4
  classDef fuse fill:#f1f3f4,stroke:#9aa0a6,color:#111111,stroke-dasharray: 5 4
```

## 案例流程：TNFR1 × VHH

亲和力成熟：五引擎文库 + 级联漏斗 + 融合排名。

![案例流程：TNFR1 × VHH](viz/scenario-tnfr1-vhh.png)

```mermaid
flowchart TB
  T0["阶段 0：FR 胚系溯源<br/>ANARCII 切分 · FR 招募位排查 → 全 FR 锁死"]:::scene
  T0 --> TA["阶段 A：热点扫描<br/>A0 界面重提 → A1 丙氨酸扫描 → A0+ / A1+ 多构象<br/>→ 三约束文件（文库放开位 / 抗原锚点 / 表位 gate）"]:::scene
  TA --> TB["阶段 B：五引擎突变文库<br/>B1 LigandMPNN · B2 AntiBMPNN · B3 IgGM · B4 RFD4（inverse folding）<br/>B5 AnewOmni 出局 → B6 统一池 7144"]:::scene
  TB --> TC3["C3 liabilities（零 GPU 前置）<br/>NG/NS · DG/DS · 氧化 · 游离 Cys · 糖基化 · pI"]:::scene
  TC3 --> TC0["C0 WT 基线：Mol-1 20 seeds<br/>ipTM 0.9519 ± 0.0004 · ipSAE(max) 0.9104 ± 0.0008"]:::core
  TC0 --> TC05["C0.5 全池 triage：Mol-1 5s×1<br/>schedule 首轮 1 seed → 达复核线补至 5<br/>label：弃置 0.9511 / 复核 0.9515（WT 锚）+ ipSAE 报告"]:::core
  TC05 --> TC1["C1 精筛：25–100s×1<br/>姿态收敛 wilson_lb ≥ 0.5 + 表位 Jaccard ≥ 0.5"]:::scene
  TC1 --> TC2["C2 正交：OpenDDE top1000 × 25s×1<br/>免 MSA 免模板 · confirm_frac 注记级"]:::scene
  TC2 --> TC4["C4 双能量<br/>Germinal relax 主轴 + MM-GBSA top200"]:::scene
  TC4 --> TC45["C4.5 ANARCII 合规<br/>CDR-only identity ≤ 70%（标记不剔除）"]:::scene
  TC45 --> TC5["C5 独立终检：ESMFold2<br/>VHH 单序列 + 仅抗原 MSA · ≥ WT 过线"]:::scene
  TC5 --> TF["融合排名<br/>0.5 × 能量秩 + 0.25 × 表位收敛秩 + 0.25 × 正交秩"]:::scene
  TF --> TD["阶段 D：交付<br/>独立终审（从原始文件全量重算）· ≤ 20 条 · ipSAE 降序"]:::scene

  classDef core fill:#e8f0fe,stroke:#4285f4,color:#111111
  classDef scene fill:#fff2cc,stroke:#e0a800,color:#111111
  classDef off fill:#fad2cf,stroke:#c5221f,color:#111111,stroke-dasharray: 5 4
  classDef fuse fill:#f1f3f4,stroke:#9aa0a6,color:#111111,stroke-dasharray: 5 4
```

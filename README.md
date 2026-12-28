# Academic Skills and Plugin Development

[English](README_EN.md) | 简体中文

面向科研与蛋白质药物设计的 **Agent Skills 插件开发仓库**。核心产出为 [protein-drug-design-plugin/](protein-drug-design-plugin/)——一个 50 技能的全链路科研技能插件。

## 仓库结构

端到端工作流管线图（mermaid，随 workflow.yaml 自动生成）：[docs/pipeline-viz.md](protein-drug-design-plugin/docs/pipeline-viz.md)


```text
Academic-skills-and-plugin-development/
├── protein-drug-design-plugin/   # ★ 核心插件（50 技能，双语 README，安装即用）
│   ├── README.md / README_EN.md  #    插件完整文档（技能清单/工作流/多 IDE 安装）
│   ├── install.sh                #    一键适配 Trae/Claude Code/Codex/Cursor 等 8 类工具
│   └── skills/                   #    50 项技能
└── scripts/                      # 维护脚本
```

## 核心插件：protein-drug-design（50 技能）

- **计算主线**（7 项自研）：序列/结构鉴定 → 靶点热点分析（可选）→ AI 结构预测与批量分析 → 分子动力学（AMBER 主力）→ 结合能与机制深化 → 亲和力成熟；外加跨引擎的远端 / 后台长任务执行层（remote-compute）
- **管理与元技能**（5 项）：skill-manager、periodic-review、project-viz、cognitive-profile、research-dream
- **全链路**（38 项收编）：文献调研、研究构思、实验设计、统计分析、学术写作、论文审查、成果展示（PPT/视频/配图/专利/实验日志）

**零命令安装**：不想敲命令？把[这段提示词](protein-drug-design-plugin/agent-install.md)复制给你的 AI 助手，它会自动完成安装。

手动快速安装（详见[插件 README](protein-drug-design-plugin/README.md)）：

```bash
git clone https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git
cd Academic-skills-and-plugin-development/protein-drug-design-plugin
bash install.sh trae     # 或 claude / codex / cursor / windsurf / opencode / openclaw
```

## 许可

插件自研部分供科研使用；收编技能沿用各自原始许可（详见[插件 README 致谢表](protein-drug-design-plugin/README.md#数据来源与致谢)）。

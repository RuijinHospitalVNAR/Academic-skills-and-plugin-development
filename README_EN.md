# Academic Skills & Plugin Development

English | [简体中文](README.md)

A **multi-plugin open-source repository** for biomedical research, protein drug design, academic publishing & grant writing, and Agent Skill governance. Plugins are split by research workflow so you can install only what you need—keeping context lean and skill triggering accurate.

---

## Plugin Suite

| Plugin | Location | Skills | Focus |
|---|---|---:|---|
| **[`protein-drug-design-plugin`](protein-drug-design-plugin/)** | This repo | **19** | **Protein Drug Design & Target Discovery**: target literature intelligence & ideation -> target hotspots & selectivity -> seq/struct analysis -> AI structure prediction (Mol-1/OpenDDE/Protenix) -> AMBER MD & binding energy -> affinity maturation -> DOE & confirmatory statistics + remote GPU execution & R&D meta-skills |
| **[`academic-writing-plugin`](academic-writing-plugin/)** | This repo | **18** | **Academic Writing, Peer Review & Grants**: bilingual reading & PaperCards -> manuscript structuring & drafting -> polishing & Chinese scientific humanization -> statistical/data reporting audit -> citation verification & pre-submission check -> mock peer review & thesis audit -> point-by-point rebuttal -> **NSFC grant coaching/audit/mock review** & patent drafting |
| **[`skill-dev-plugin`](skill-dev-plugin/)** | This repo | **4** | **Agent Skills & MCP Governance**: scientific skill/MCP catalog discovery (`find-science-skills`) -> lifecycle ledger & dedup (`skill-manager`) -> Skill & MCP critic review (`skill-criticagent` / `mcp-criticagent`) |
| **[`Scientific-Figure-Skills`](https://github.com/RuijinHospitalVNAR/Scientific-Figure-Skills)** | Sister repo | Separate | **Scientific Figures, PPT & Animation**: publication-grade data/bioinformatics/schematic figures (`draw-nature-figures`) + academic slide decks (`visual-deck-builder` / `paper2ppt` / `image2ppt`) + chart atlas (`bizard`) + animations (`manim-agent`) |

---

## Quick Install

### Option 1: Zero-Command Agent Prompt (Recommended)

Copy and paste the prompt below into your AI assistant (**Claude Code / Trae / Google Antigravity / Codex CLI / Cursor / Windsurf / OpenCode / OpenClaw**):

```text
Please install the RuijinHospitalVNAR research skill plugins for me. Plugins to install: protein-drug-design, academic-writing (change to "all" or add "skill-dev" as needed).
Follow these steps strictly and report after each step:
1. Clone the repo to /tmp/academic-skills-repo (or ~/.academic-skills-repo if /tmp is not writable):
   git clone --depth 1 https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git /tmp/academic-skills-repo
2. Detect your current agent environment target:
   claude | trae | antigravity | codex | cursor | windsurf | opencode | generic
3. Run the unified installer:
   bash /tmp/academic-skills-repo/install.sh <target> protein-drug-design academic-writing
4. Verify key installed skills exist (e.g., protein-design-workflow, target-hotspot-analysis, writing-workflow, nsfc-grant-writer).
5. Report total installed skills, destination directory, and whether a session restart or Rules snippet is needed.
```

See **[`AGENT_INSTALL.md`](AGENT_INSTALL.md)** for agent-specific prompts (including cross-repo installation with `Scientific-Figure-Skills` and `--symlink` dev mode).

### Option 2: CLI Install

```bash
git clone https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git
cd Academic-skills-and-plugin-development

bash install.sh list
bash install.sh claude protein-drug-design
bash install.sh trae protein-drug-design academic-writing
bash install.sh antigravity all --symlink
```

## License

In-house plugins and scripts are provided for academic research; adapted third-party skills retain their original licenses.

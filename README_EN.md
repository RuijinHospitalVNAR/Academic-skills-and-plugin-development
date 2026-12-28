# Academic Skills and Plugin Development

English | [简体中文](README.md)

A repository for **Agent Skills plugin development** for research and protein drug design. The main deliverable is [protein-drug-design-plugin/](protein-drug-design-plugin/) — a 50-skill full-chain research plugin.

## Repository Layout

End-to-end pipeline diagram (mermaid, auto-generated from workflow.yaml): [docs/pipeline-viz.md](protein-drug-design-plugin/docs/pipeline-viz.md)


```text
Academic-skills-and-plugin-development/
├── protein-drug-design-plugin/   # ★ core plugin (50 skills, bilingual README, install-and-use)
│   ├── README.md / README_EN.md  #    full plugin docs (skill list / workflow / multi-IDE install)
│   ├── install.sh                #    one-shot adapter for Trae/Claude Code/Codex/Cursor etc. (8 targets)
│   └── skills/                   #    50 skills
└── scripts/                      # maintenance scripts
```

## Core Plugin: protein-drug-design (50 skills)

- **Computation mainline** (7 in-house): sequence/structure identification → optional target hotspot analysis → AI structure prediction & batch analysis → molecular dynamics (AMBER-first) → binding energy & mechanism deepening → affinity maturation; plus the cross-engine remote / background long-job execution layer (remote-compute)
- **Management & meta** (5): skill-manager, periodic-review, project-viz, cognitive-profile, research-dream
- **Full chain** (38 adopted): literature research, research ideation, experiment design, statistical analysis, academic writing, manuscript review, presentation (slides/video/figures/patents/experiment logs)

**Zero-command install**: copy [this prompt](protein-drug-design-plugin/agent-install.md) to your AI assistant and it installs everything for you.

Manual quick install (details in the [plugin README](protein-drug-design-plugin/README_EN.md)):

```bash
git clone https://github.com/RuijinHospitalVNAR/Academic-skills-and-plugin-development.git
cd Academic-skills-and-plugin-development/protein-drug-design-plugin
bash install.sh trae     # or claude / codex / cursor / windsurf / opencode / openclaw
```

## License

In-house portions are for research use; adopted skills retain their original licenses (see the [plugin acknowledgements](protein-drug-design-plugin/README_EN.md#data-sources--acknowledgements)).

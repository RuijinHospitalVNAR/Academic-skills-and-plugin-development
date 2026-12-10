# Protein Drug Design & Full-Chain Research Skills Plugin (protein-drug-design)

English | [简体中文](README.md)

A **full-chain** protein drug design skill plugin (v0.9.15, **48 skills**):

- **Computation mainline** (5 in-house skills, empirically distilled): **sequence/structure identification → AI structure prediction & batch analysis → molecular dynamics validation → binding energy & mechanism deepening → affinity maturation**
- **Management & meta** (5): skill-manager, periodic-review, project-viz, cognitive-profile, research-dream
- **Full-chain extensions** (38 adopted skills): literature research → research ideation → pre-collection experiment design & preregistration → post-collection statistical analysis → academic writing → manuscript review → presentation (slides/video/figures/patent drafts/experiment logs)

## Directory Layout

```text
protein-drug-design-plugin/
├── .trae-plugin/plugin.json          # Plugin manifest (entry declaration)
├── workflow.yaml                     # Workflow config (11 stages/data contracts/extension points)
├── install.sh                        # Multi-IDE / desktop-agent installer
├── data/                             # Skill ledger + append-only audit log (skill-manager)
├── templates/skill-template/         # New-skill skeleton template
└── skills/                           # 48 skills (incl. skill-manager)
    ├── (computation mainline, 5)     # seq-struct-analysis / structure-prediction-analysis /
    │                                 # md-simulation-workflow / protein-design-workflow / affinity-maturation
    ├── (management & meta, 5)        # skill-manager / periodic-review / project-viz /
    │                                 # cognitive-profile / research-dream
    ├── (research chain, 18)          # academic-writing / bizard / scispark / experiment-design /
    │                                 # statistical-analysis / papercheck / visual-deck-builder / ...
    └── (nature-skills, 20)           # nature-writing / nature-reviewer / nature-paper-card /
                                      # nature-figure / nature-paper-to-patent / ...
```

## Skills

### Computation mainline (5 in-house)

| Skill | Content | Provenance |
|---|---|---|
| **seq-struct-analysis** | Three-step family identification (BLAST/Jackhmmer/MMseqs2 + Foldseek/TM-align); data acquisition (NCBI/UniProt/RCSB/AFDB + **local SAbDab2 cache**/CoVAbDab/OAS/IMGT/IEDB); antibody numbering (**ANARCII transformer first — VNAR requires `-t vnar`**); MEME motif discovery | Full case: 290aa unknown protein → α/β-hydrolase verdict |
| **structure-prediction-analysis** | AF3/Protenix/OpenDDE batch inference (MSA-first + multi-GPU round-robin + slim transfer); dual-axis quadrant analysis (targeted epitope + membrane-side accessibility) | MC2R/MC4R VNAR project (151 candidates × 100 seeds) |
| **md-simulation-workflow** | Full AMBER pipeline (BCC/RESP parameterization → tleap triple-guards → equilibration/production → cpptraj); convergence dual-criteria (core-region RMSD + block-average SEM); five-engine comparison; CpHMD/QM/MM/MM-GBSA protocols | A9 uricase + 48-system 500–769ns extension |
| **protein-design-workflow** | Task routing, 11-stage data contracts, compute scheduling, scenario configuration layer, extension onboarding | Orchestration design + MC4R/GLP1R/TNFR1 scenarios |
| **affinity-maturation** | Multi-site antibody/nanobody affinity maturation, cross-engine mutant libraries, cascade funnels, fused ranking | TNFR1 campaign |

### Management & meta

**skill-manager** — skill lifecycle governance: semi-automatic add (compare-then-decide absorb/merge/reject), ledger + append-only audit log, single & batch modes (see dedicated section below).

**periodic-review** — cross-project periodic review (daily/weekly/monthly/quarterly/annual; meta-workflow skill, not registered in workflow.yaml stages): aggregates per-project `handoff-*.md` into a weekly status matrix (machine-aggregated section vs. user-decision section kept separate; the latest weekly "priorities" act as the default action order for subsequent sessions); monthly priority-fulfillment audit & lesson-promotion review; quarterly publication/delivery anchor assessment (forward-looking layer); new-session cold-start protocol. Ships a portable **daily_audit trio** in `scripts/` (read-only static auditor v1.1: cron-03:00 output anomaly patrol with `--since-days` time window, headerless BLAST TSV false-positive guard, same-file dedup; 5-step deployment guide in SKILL.md).

**project-viz** — Mermaid project-progress visualization: gantt/timeline progress charts, pipeline/workflow diagrams, handoff-text→timeline retrospectives; a pre-commit hook auto-refreshes the progress chart on handoff changes.

**cognitive-profile / research-dream** — (adopted) incremental user-preference profiling / research memory consolidation (USER·SOUL·MEMORY + periodic "dream" consolidation).

### Full-chain extensions (38 adopted)

| Category | Skills |
|---|---|
| Literature & ideation | scispark, sci-employee-deep-research, giiisp-paper-search-apis, nature-academic-search, nature-literature-pipeline, nature-citation, nature-paper-card |
| Design & statistics | experiment-design (preregistration/DOE/power), statistical-analysis, research-baseline-builder, nature-statistics, nature-experiment-log |
| Writing & review | academic-writing, scientific-humanization, papercheck, thesis-audit-reviewer, nature-writing, nature-polishing, nature-reader, nature-reviewer, nature-response, nature-ref-verifier |
| Presentation & translation | visual-deck-builder, bizard (798-example biomedical figure atlas), practical-course-producer, manim-agent, giiisp-scientific-image-generation, nature-paper2ppt, nature-image2ppt, nature-figure, nature-paper-to-patent |
| Proposals & data compliance | nature-proposal-writer, nature-data, nature-downloader |
| Tooling & meta | find-science-skills, skill-criticagent, mcp-criticagent, nature-shared |

> Trigger-surface governance: the 4 skills overlapping the computation mainline (experiment-design / statistical-analysis / scispark / research-baseline-builder) carry **boundary statements** in their descriptions (e.g. "MD convergence criteria go to md-simulation-workflow") to prevent double-triggering.

## Workflow Overview

```text
[0a]scispark ideation ─[0b]experiment-design preregistration
  v
FASTA ──[seq-struct-analysis]──> family verdict + structural anchor
   └──[structure-prediction-analysis]──> model.cif + confidence ──> quadrant / pocket analysis
          └──[md-simulation-workflow]──> prmtop (guarded) ──> trajectories + convergence ──> ΔG±SEM / mechanism
                └─[statistical-validation]─[writing]─[review]─[presentation]
```

Full contracts for the 11 stages: [workflow.yaml](workflow.yaml).

**Pipeline diagram**: the end-to-end pipeline chart generated from workflow.yaml is in [docs/pipeline-viz.md](docs/pipeline-viz.md).

## Installation (multi-IDE / desktop agents)

**Zero-command install**: paste the prompt from [agent-install.md](agent-install.md) to your AI assistant — it clones, detects, installs and verifies automatically (Chinese & English prompts included).

The repo ships `install.sh`, which copies `skills/` into each tool's skill directory:

| Target | Command | Skill directory |
|---|---|---|
| Trae / Trae CN | `bash install.sh trae` | `~/.trae-cn/skills` (or `~/.trae/skills`) |
| Claude Code | `bash install.sh claude` | `~/.claude/skills` |
| OpenAI Codex CLI | `bash install.sh codex` | `~/.codex/skills` (`$CODEX_HOME`) |
| Cursor | `bash install.sh cursor` | `~/.agents/skills` + rules pointer line |
| Windsurf | `bash install.sh windsurf` | `~/.agents/skills` + rules pointer line |
| OpenCode | `bash install.sh opencode` | `~/.config/opencode/skills` |
| OpenClaw / desktop agents | `bash install.sh openclaw` | `~/.agents/skills` (agents-skills spec) |
| Help | `bash install.sh list` | — |

Rationale: the Agent Skills spec (agentskills.io) is the emerging cross-tool standard; tools differ only in skill-directory location. Cursor/Windsurf have no native loader — the script prints a pointer line to add to project rules. Community CLI alternative: `npx skills add RuijinHospitalVNAR/Academic-skills-and-plugin-development --skill '*' --yes --copy`.

### Skill visibility & language strategy

Skills have two layers: **description** (always-on in the system prompt, decides triggering — what the audience sees first) is fully bilingual (Chinese skills carry an `EN:` summary line; English skills carry Chinese trigger aliases). **Bodies & references** (loaded on trigger) remain primarily Chinese: the provenance records are native Chinese and mechanical translation would distort them; heavy references will be English-localized incrementally as needed.

### Runtime deps, self-test entry & external assets (protein-design-workflow core)

- **Python deps**: Python ≥3.10 + `pyyaml` (scenario config) + `numpy` (quantiles) + `biopython` (geometry gates, imported lazily). The schema validator has zero dependencies; `pip install pyyaml numpy biopython` is enough.
- **Self-test entry**: `python3 skills/protein-design-workflow/core/pdd.py selftest` — 10 regression groups run on a synthetic scenario plus the repo's own `scenario.yaml` files (never sequences/MSAs/structures) and need **no external assets**. GitHub Actions (`.github/workflows/core-selftest.yml`) runs the same entry on push/PR (Python 3.10/3.12 matrix) and additionally checks that no case `sequences/` is committed, that a clean clone reports missing assets for real scenarios, and that the template fails by design at its id.
- **External assets for real scenarios**: target/control `sequences/`, MSAs, reference structures and engine outputs of the three cases (`mc4r-vnar` / `glp1r-vhh` / `tnfr1-vhh`) are **not in the public repo** (`.gitignore`). On a clean clone `validate` reports exactly which assets are missing; place them per each case README to pass. "Fully validated locally" and "what the public repo contains" are two different things. Structure-prediction engines (Mol-1 / OpenDDE / AlphaFold3) come from the deployment side; the core only writes inputs and parses results and never schedules GPUs.

## Skill Lifecycle Management (skill-manager)

The built-in `skill-manager` skill governs add/merge/remove for all plugin skills:

- **ADD (semi-automatic)**: signal capture (≥2 recurrences / >1h debugging / user-named) → draft generation (asks the user at key points) → `compare.py` similarity vs existing skills (description Jaccard + body bigram + trigger conflicts) → three-way decision (**absorb / merge / reject**) → `ledger.py` registration
- **REMOVE**: signals (platform sunset / long-untriggered / superseded) → user confirmation → automatic tar backup + three-location cleanup + workflow.yaml reference removal
- **Traceable & auditable**: `data/skills-ledger.json` (full decision history per skill) + `data/audit-log.jsonl` (**append-only**, with user_confirmed flag)
- **Single & batch modes**: individual commands or `ledger.py batch <file>`; `--dry-run` supported

## Data Sources & Acknowledgements

| Resource | Purpose | Source |
|---|---|---|
| NCBI E-utilities / BLAST / IgBLAST | Sequence search & acquisition | ncbi.nlm.nih.gov |
| UniProt REST | Protein annotation | uniprot.org |
| RCSB PDB / AlphaFold DB | Structure downloads | rcsb.org / alphafold.ebi.ac.uk |
| SAbDab2 & AI/ML training set | Antibody–antigen structures with splits | Capel et al. 2026, bioRxiv doi:10.64898/2026.06.16.732554; Zenodo 20083995 (CC-BY 4.0) |
| CoVAbDab / OAS | Antibody sequence databases | OPIG (opig.stats.ox.ac.uk) |
| Bizard atlas | [openbiox/Bizard](https://github.com/openbiox/Bizard) | 798 reproducible R/Python/Julia figure tutorials & gallery index (CC-BY-NC) |
| ANARCII | Antibody numbering (transformer, native VNAR model) | github.com/oxpig/ANARCII (BSD-3) |
| MMseqs2 / HMMER / Foldseek / MEME Suite | Sequence/structure search & motifs | respective official channels |
| nature-skills | 20 adopted skills | github.com/Yuan1z0825/nature-skills (Apache-2.0) |
| ipSAE (Dunbrack Lab `ipsae.py`) | Interface confidence: optional second S0.5 axis + geometry criterion; `core/vendor/ipsae.py` is the **unmodified** official script (license notice retained) | github.com/DunbrackLab/ipSAE (MIT) |

## Extending

- **Add a skill**: go through the skill-manager flow, or manually copy `templates/skill-template/` → trigger-only frontmatter → register in `workflow.yaml` → add keywords to `plugin.json` → `ledger.py add`.
- **Add an MD engine**: register in `md-simulation-workflow/references/md-engine-comparison.md`; zero orchestrator changes.
- **Shared conventions**: official tools first; completion judged by finalization markers, never file existence; all parameters carry provenance; one handoff per project.

## Changelog

- **0.9.15** (2026-12-10): **PAE policy — Mol-1 runs at ≥5 seeds must compute PAE** — engines gain two declaration fields: `pae_required_min_seeds` (threshold) and `pae_run_flag` (the runner switch verbatim). For protocols whose seed count reaches the threshold: ① `schedule` annotates every `requests.jsonl` row with `pae_required: true` + `pae_run_flag` and reminds the runner in its summary; `build-controls` annotates controls at or above the threshold the same way; ② `cache --requests` verifies via `full_data_path` (never guessing) that every registered result carries full_data PAE and **rejects registration when PAE is missing**, telling the runner to re-run with the switch; the `--inputs-glob` mode used for historical results only counts and warns. The Mol-1 (primary) engines of MC4R / GLP1R / TNFR1 all declare the threshold of 5. The screening-side guard ("missing PAE never passes silently" → INCOMPLETE once the second axis is enabled) remains as the second line of defense. Self-test [9] adds PAE-policy cases (5-seed annotation + missing-PAE rejection + with-PAE pass + inputs-glob counting + a 3-seed protocol staying unenforced).
- **0.9.14** (2026-12-10): ① **A directory-level glob with stray non-result files no longer scans to nothing** (`results.scan_records`): the old code only fell back to the `**/summary_glob` expansion when the glob matched no file at all — one summary CSV dropped next to the job directories made `label` / `geometry` scan 0 records and mark the whole batch as "no result"; now any directory in the expansion triggers the nested expansion and non-result files are filtered by the layout regex. ② The **full MC4R ternary ipSAE survey** (OpenDDE; report-only, no gate) is recorded in the scenario notes: pN162 0.662, α-MSH 0.388, setmelanotide 0.351, SHU9119 0.021 (while ipTM sits at 0.93–0.95 for all of them, with no discrimination); RFD4 ternary c35 0.735 / c44 0.589 / c34 0.191; the 19 early ternary design jobs (99 records) are all 0 (ipTM 0.59–0.67). Ternary still has no gate (no same-type negative; the reading is positional confidence, not agonism / antagonism). Self-test [8] gains the glob case.
- **0.9.13** (2026-12-10): **ipSAE second axis wired into MC4R, calibrated per engine × assembly** — ① ipSAE gate lines are now configured per `gates.s05.ipsae.<engine_key>.<assembly>`: binary vs ternary complexes of the same engine, and different engines, have different PAE distributions, so a line only applies to the combination it was calibrated on; `label` resolves lines per row assembly, and a combination without lines is report-only. The engine-agnostic shorthand `ipsae_discard / ipsae_review` is kept; precedence: threshold table → engine × assembly → shorthand. ② **Closes a v0.9.12 hazard**: scheduling (near-gate / promotion top-up) reused the gate-name table that now contained ipSAE keys, so `near_gate: s05_ipsae_discard` would have been accepted and then compared ipTM medians against an ipSAE line; `validate` and runtime now both reject it (`SCHEDULING_GATE_KEYS`), and the scheduling table carries no ipSAE lines. ③ Semantic validation: ipSAE lines must reference declared engines / assemblies and keep discard < review. ④ **MC4R enables OpenDDE × binary**: lines 0.150 / 0.453 derived from real data with the same quantile rule as S0.0 (background = the 64 PAE-bearing OD binary designs: RFD4 review pool 46 + S1 orthogonal 100-seed pool 18, design-level seed medians; positive pN162 0.544, three negatives ≤ 0.039, separation passes); on the real S1 OD 100-seed results (18 candidates × 100 seeds) → PASS 2 / REVIEW 1 / DROP 15, value-for-value identical to the standalone script. **Mol-1 and ternary are report-only**: an audit found that none of MC4R's historical Mol-1 batches (6100 background + 15 control summaries) carry full_data PAE, so enabling it requires re-running controls and a background stratum with `--need_atom_confidence true` and then deriving lines (steps added to the scenario README); ternary has no gate because the pN162 control binds a different epitope and there is no same-type negative. ⑤ Self-test: [2] grows to 19 cases (ipSAE engine / assembly / ordering + scheduling isolation); [9] adds per-engine × assembly resolution and no-cross-use assertions. MC4R flow diagram updated.
- **0.9.12** (2026-12-09): **adds ipSAE interface confidence as an optional second S0.5 axis** — ① The core vendors the official `ipsae.py` (Dunbrack Lab, MIT license, byte-identical to upstream) and runs it **as-is** in-process (`vendor/ipsae.py` + `pdd_core/ipsae.py`) — the formula is **not re-implemented**; the wrapper only adapts key names (Mol-1 / OpenDDE `token_pair_pae`, AF3 `pae`), executes in a temp dir, and parses the official table; cutoffs fixed at PAE 10 / distance 10. ② **Either axis failing downgrades the label**: setting `gates.s05.ipsae_discard` / `ipsae_review` enables the axis and `label` keeps the worse of the ipTM-axis and ipSAE-axis verdicts; new columns `median_ipsae` / `s05_iptm` / `ipsae` / `n_ipsae_seeds` / `ipsae_missing_seeds` keep each axis and the missing-reading detail; **missing PAE never passes silently** — with the axis on, no computable reading at all → INCOMPLETE, some seeds missing → judged on the rest and annotated. ③ `geometry.criteria.min_ipsae` is the structure-level criterion (missing PAE → INCOMPLETE); `geometry.ipsae.report` is report-only and changes no label; `variant` selects max (better of both directions) or asym (binder→target). ④ PAE file lookup never guesses: a record with a sample index only accepts its own full_data and **never borrows another sample's PAE** (a hazard caught during parity testing); lab AF3 layouts use `results.full_data_glob`. ⑤ Both case scenarios ship with **report-only, no gate line** (no production gate value changed); lines must be calibrated per engine — absolute values are not comparable across engines and `calibrate` derives no ipSAE line. ⑥ Parity: synthetic data matches the official CLI subprocess and the closed-form solution for constant PAE; existing official outputs from two real projects (Mol-1 20-seed baseline, 630 AF3 samples) match value-for-value with zero deviation. New self-test [9] (11 groups).
- **0.9.11** (2026-12-09): sixth-review fixes — ① **Multi-seed historical jobs sharing one job name are evaluable**: historical jobs registered via `cache --inputs-glob` (e.g. one input JSON whose `modelSeeds` lists 100 seeds) legitimately carry several seeds under one job name with a per-seed fingerprint; the old manifest index keyed by job name treated this as "one job with several fingerprints" and rejected the whole manifest. `label` / `geometry` now index the manifest by the four-tuple **engine / protocol / job name / seed** and credit each seed; only the same four-tuple mapping to different input fingerprints is rejected. ② **Historical reuse accepts registered files only**: reused-job results are read exclusively from the `result_path` of reused rows in `evaluation.jsonl`; a same-name same-seed file that is not registered (e.g. an extra directory swept into `--results` / `--root`) no longer mixes in — previously it diluted 0.80/PASS to 0.475/REVIEW, and after the registered file was deleted the unregistered one took its place and the report still said 5/5. Unregistered files are now counted in the new `n_unregistered` column and ignored; a missing registered file follows the missing-run verdict (PENDING + `missing_seeds`). The geometry "covered" set is now (job, seed)-granular so missing seeds of a multi-seed job get synthesized missing-result records. ③ **Full-index CIF matching**: structure matching extracts the whole `_sample_<N>` index and compares integers — sample 1 with a missing CIF no longer takes sample 10's structure (mainly affects historical `--all-samples` diagnostics; the three real layouts were re-verified and unaffected); when summaries carry no index but the directory only holds indexed CIFs, nothing is guessed. New self-test [6d].
- **0.9.10** (2026-12-09): **protocols hard-pinned to s×1** — ① the schema constrains `protocols.*.samples` to `maximum=1`: samples are pseudo-replicates (same seed shares featurization, only the diffusion noise is re-drawn; ICC evidence in SKILL.md §7), so `samples > 1` now fails validation and historical 5×5-style batches can no longer be produced; the schema previously only required `minimum: 1` and did not stop them. ② The core reads sample 0 only (engines write structures in descending `ranking_score`, so sample 0 is each seed's best; verified 5/5 seeds on real OpenDDE ternary output); `geometry --all-samples` is explicitly a within-seed pose-consistency diagnostic and never treats samples as independent observations. ③ MC4R wording corrected: "25 samples" becomes "5 seeds × 5 samples, effective seed n=5"; `25/32` is a residue count (25 of 32 experimental contact residues reproduced), unrelated to the sample count and unchanged; the scenario states all future runs (including OpenDDE ternary) use s×1, and the historical 5×5 batch is not re-run because aggregating by seed is equivalent. ④ New self-test [2b]: all four scenario protocols are s×1.
- **0.9.9** (2026-12-09): fifth-review fixes — ① **Reused seeds are no longer dropped from labels after cache reuse**: `schedule` now also writes a complete **evaluation manifest** `evaluation.jsonl` (reused historical jobs + newly submitted jobs; reused rows carry the `result_path` / `result_sha256` verified at registration). The existing submission manifest `requests.jsonl` keeps serving the runner and `cache` registration. `label` / `geometry` automatically read the reused historical results listed in the evaluation manifest (they count even when the historical directory is outside this round's `--results` / `--root`; content differing from the registered sha is rejected; a missing file is treated as a missing result), and a file overlapping the scanned range is read only once. Previously a top-up round labeled against the submission manifest alone dropped the reused seed (target 5, reused 1, submitted 4 → 4/4). ② **Multi-sample geometry no longer reads the wrong structure**: Mol-1 / OpenDDE keep several samples' summaries and CIFs in one directory; the old reader fell back to the first CIF in the directory when the current sample's CIF was missing, assigning sample 0's structure to sample 1. Structures are now matched on the **full sample index**; a missing structure stays empty and the sample becomes INCOMPLETE (counted in the pass-fraction denominator), so `--all-samples` analysis is no longer contaminated. AF3's single-sample directories (CIF names without an index) still resolve as before. Records with a summary but no structure are always kept, never silently skipped. Self-test expanded to 10 groups.
- **0.9.8** (2026-12-09): fourth-review fixes — ① **Result attribution is verified on four axes** (engine / protocol / job name / seed): `label`/`geometry` require the seed parsed from the result directory to equal the manifest's seed for that job. A misplaced result (e.g. seed 1001's output dropped into seed 1000's job directory) is not credited to any expected seed; it is counted in `n_misplaced`, annotated "放错目录，已忽略", and the seed is still treated as missing — it can no longer pad a candidate to PASS. `geometry --protocol` only accepts manifest jobs of that protocol, so same-seed records from other protocols are no longer mixed in. ② **PENDING / INCOMPLETE rows carry no S1 promotion signal**: both `s1_in_pool` and `s1_axis2_highconf` are set to null while `median_iptm` is kept for inspection — downstream code filtering only the s1 columns cannot advance an unfinished candidate. ③ **Overlapping `--results` globs are deduplicated** by normalized file path (previously two readings 0.20/0.90 plus an overlapping path became 0.90/PASS); independent repeat measurements from different files are still kept.
- **0.9.7** (2026-12-09): third-review fixes — ① **Partial runs no longer pass silently**: `label`/`geometry` check the request manifest as the expected seed set; several seeds scheduled but only some returned → **PENDING** (top-up incomplete, no verdict; `missing_seeds` lists what is missing); first-round single-seed triage keeps its wording. Geometry synthesizes a record for scheduled jobs with no summary at all so they enter INCOMPLETE instead of vanishing; an empty batch returns 1 and overwrites the old geometry reports with empty tables. ② **Scheduling and labeling share "median per seed first, then median over seeds"**: one seed repeated 3× at 0.90 with two others at 0.20 → 0.20 (previously `schedule` took the median of all 5 readings → 0.90 and wrongly promoted); repeat counts are only recorded in `n_cached`. ③ **An explicitly empty manifest ≠ omitting `--requests`**: an all-cache-hit `schedule` writes an empty `requests.jsonl`; previously an empty manifest fell back to scanning other jobs by name, now it only reports "no planned jobs". ④ Cached result paths are normalized (absolute at registration, `abspath` before comparison at load): the same result registered once relative and once absolute can no longer bypass the cross-cache provenance check.
- **0.9.6** (2026-12-09): second-review fixes — ① labeling/geometry now aggregate per candidate × **input fingerprint**: the same candidate ID re-scheduled after an input change is two input versions and is **emitted separately** with a warning (previously mixing two request manifests merged 0.90/PASS and 0.20/DROP into 0.55/REVIEW); passing one manifest = selecting that version. ② Dual-engine plans can be registered per engine: the registrar only processes manifest rows for the current engine/protocol and recomputes each job's fingerprint with its own engine (previously it used the current engine for the other engine's jobs and falsely reported "changed after planning"). ③ Missing results no longer disappear: the manifest is the expected result set — scheduled but no result → INCOMPLETE; a whole batch with no matches returns rc=1 and `--csv` writes header only (stale CSV overwritten); geometry pass fraction uses all samples as denominator (parse failures count, never as pass) — 1 PASS + 1 parse error → INCOMPLETE. ④ Cross-cache provenance conflicts rejected: `load_cache` errors when one result is registered to two fingerprints; `--inputs-glob` mode is annotated "caller must guarantee the input is what actually ran". ⑤ AF3 v2 path mode (backup) writes absolute paths + `pairedMsa: ""` (explicit disable); v1 inline stays the current entry. ⑥ Historical-migration guidance corrected: re-scheduling creates fingerprinted new job names, so old outputs must be registered via `--inputs-glob` against the original inputs. Self-test expanded to 9 groups.
- **0.9.5** (2026-12-09): functional-review fixes — ① AF3 MSA compatibility: v1 `unpairedMsa` now carries the A3M **body** (previously a path by mistake), v2 selectable via `msa_delivery: path`; write-verification branches by field type; cache fingerprints hash the MSA **body** (format_version 2 — inline and path forms of the same content share one identity). ② Cross-round aggregation: `label` / `geometry --requests` merge first-round and top-up jobs per candidate × engine × protocol × assembly with seed as the statistical unit (previously one candidate's 5 seeds became 5 labels). ③ Cache attribution: job names carry a short input-fingerprint tag; one result registers to exactly one input; same name+seed with multiple inputs is rejected; post-planning input edits are rejected. ④ Threshold status & acceptance: `status=ready/provisional`, `accepted`; provisional tables cannot drive top-up seeding or labeling; NaN gate values/readings rejected; geometry is tri-state PASS/FAIL/INCOMPLETE (missing required readings no longer pass silently); `schedule` reads scenario gates directly. ⑤ Control seeds bound per protocol (`seed_list_protocols` / `seed_list_by_protocol`); `calibrate` no longer pre-filters away a control's custom seed. ⑥ Three cases synced: GLP1R AF3 controls take the protocol's 100 seeds, s1 scheduling explicitly disabled, main line restated as patent-representative review + cross-engine comparison; TNFR1 promotion reads the `gates.s05` formal line, distribution table is diagnostic only; MC4R gains a validation-status overview. ⑦ Core self-test expanded to 8 groups and wired into GitHub Actions; bilingual READMEs document deps / self-test / external assets.
- **0.9.4** (2026-12-08): pre-release audit fixes — cache input/result binding verification (reject registration after inputs change post-planning), normalized candidate-ID collision rejection, threshold-table engine/protocol provenance checks, non-numeric `iptm` rejection, non-strict `validate` error path with friendly placeholder errors; template/TNFR1 baseline/workflow stage wording aligned. The public repo excludes the three case `sequences/` directories.
- **0.9.3** (2026-12-08): scenario-agnostic protein-design-workflow core plus MC4R/GLP1R/TNFR1 scenarios; pre-submission sequence deduplication, full-input cache reuse, near-gate/promotion seed top-up; S3 geometry hard gates and RFD4 playbooks moved into scenario directories.
- **0.9.2** (2026-12-08): S0.5 briefly fixed at 5 seeds (superseded by the on-demand top-up in 0.9.3); deduplication and full-input+seed cache reuse retained.
- **0.9.1** (2026-12-08): new `schedule` / `cache` core commands and full-input fingerprints (including MSA content SHA256); three scenarios wired for on-demand seed top-up (GLP1R keeps deduplication/reuse only).
- **0.9.0** (2026-12-08): core and scenarios decoupled — `core/` + `scenarios/`, `_template` plus three case configs, S3 geometry gates and scenario playbooks moved out of the generic skill.
- **0.7.0** (2026-11-12): periodic-review deepened into the five-layer review — new daily layer (portable daily_audit trio v1.1: --since-days time window / headerless BLAST TSV false-positive guard / same-file dedup), monthly/quarterly/annual procedures, new-session cold-start protocol; README reconciliation (bizard / cognitive-profile / research-dream registered, 0.5–0.6 changelog backfilled).
- **0.6.0** (2026-10-19): added project-viz (#47, Mermaid progress/pipeline visualization + pre-commit auto-refresh hook).
- **0.5.0** (2026-10-08): adopted bizard (openbiox/Bizard, CC-BY-NC, 798-example biomedical figure atlas); periodic-review (#46, cross-project periodic review) joined on 2026-10-15 under this version.
- **0.4.0** (2026-09-20): added the skill-manager lifecycle module (semi-automatic generation → compare-based absorb/merge/reject → ledger + audit; single/batch modes; all 48 skills registered).
- **0.3.0** (2026-09-20): adopted the complete nature-skills suite (20 skills, bilingual descriptions); added multi-IDE/desktop installer `install.sh`; removed platform-bound world-threads-entry.
- **0.2.0** (2026-09-20): adopted 20 research-chain skills (4 boundary statements), 6 full-chain stages registered.
- **0.1.1** (2026-09-20): data-acquisition module (general + antibody–antigen + local SAbDab2 cache); ANARCII guidelines; endpoint sanitization.
- **0.1.0** (2026-09-20): initial skeleton.

## License

In-house portions are for research use. Adopted skills retain their original licenses (nature-skills under Apache-2.0; others per their release terms, with upstream attribution preserved inside each skill directory). When citing protocols, please also cite the upstream tools and databases (see Acknowledgements).

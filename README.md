# Adaptive Autonomy for Coding Agents: Measurement and a Collaboration Router

Code, prompts, annotations and report for a one-semester directed study (Fall 2026) on how
control shifts between humans and coding agents, and how an agent could choose its level of
autonomy and interaction mode per subtask.

The full write-up is [`final_report/final_report.pdf`](final_report/final_report.pdf).

## What is here

| Folder | Contents | Report section |
|---|---|---|
| `analysis_full/` | Annotation pipeline for SWE-chat: session normalization, compact views, phase / autonomy-mode annotation with Claude Sonnet, schema validation, deterministic aggregation. Prompts, JSON schemas, version config, and the versioned annotations of the 100-session shard. | §3, §4 |
| `outputs/` | Aggregated results of the 24-session pilot, the 5-user signature study and the CollabSkill check (CSV + Markdown). | §4, §5 |
| `analysis_full/profile_feasibility/` | Study 3 code, prompts and pre-registrations (can logs reveal what users know?). | §6 |
| `knowledge_needs/` | Typed knowledge base for SWE-bench Verified (448 test tasks): extraction scripts, prompts, taxonomy, and the released item table `releases/knowledge_items_test448_v1.csv`. | §7.3 |
| `mode_prototype/` | Clickable prototype of the collaboration router and the seven interaction modes (static web page, no build step). | §7.1–7.2 |
| `src/`, `app.py`, `tests/` | Streamlit explorer for SWE-chat and CollabSkill, with sampling code and tests. | §3 |
| `final_report/` | LaTeX sources, bibliography, figures, and the scripts that regenerate every figure. | all |
| `tools/build_public_repo.py` | Builds this release from the working project (pseudonymization and exclusions). | — |

`CLAUDE.md` is the research protocol the annotation pipeline follows (definitions of the
L1–L5 observed autonomy modes, taxonomies, quality checks).

## Data and privacy

- **Raw data is not included.** SWE-chat and CollabSkill must be obtained from their authors;
  place them under `data/swe-chat/` and `data/collabskill/` to rerun preprocessing.
  Normalized transcripts, compact views, raw model responses and run logs are also left out.
- **User and repository ids are pseudonymized.** The five users discussed in the report are
  `U1`–`U5`; all other users are `user_<hash>` and repositories `repo_<hash>`. The hash salt
  was not saved, so the mapping cannot be reversed from this release.
- Short evidence quotations from the logs remain in the annotation files, because every
  label must be checkable against its evidence.
- The pilot is not a population sample: no percentage in `outputs/` is a SWE-chat-wide estimate.

## Reproduce

```bash
python3 -m pip install -r requirements.txt matplotlib
python3 final_report/make_figures.py          # regenerates final_report/figures/
cd final_report/latex && latexmk -pdf main.tex # rebuilds the report
```

Prototype:

```bash
python3 -m http.server 8771 --directory mode_prototype   # then open http://localhost:8771
```

Prototype screenshots in the report come from `final_report/prototype_figs/shoot.py`
(headless Chrome) and `crop.py`.

Rerunning annotation requires the raw data and the Claude CLI; see
`analysis_full/configs/versions.json` and `analysis_full/scripts/run_sonnet_shard.py`.

## Related code

The simulator experiments build on the PPP / UserVille code of Sun et al. (2026) and on
ImpossibleBench (Zhong et al., 2025); those repositories are not redistributed here.

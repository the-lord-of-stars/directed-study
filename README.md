# Adaptive Autonomy for Coding Agents: Measurement and a Collaboration Router

This repository accompanies a one-semester directed study (CMU, Fall 2026) on human–agent
collaboration in coding. The guiding question is whether an agent that switches among
collaboration modes, guided by a prediction of the user, serves users better than an agent
fixed to a single mode.

The study answers three sub-questions on real coding-agent logs (SWE-chat):

1. **Does collaboration change within a session?** Yes. Sessions move between observed
   autonomy modes, mostly agent-led consultation (L3) with brief approval checkpoints (L4).
2. **Do repeated users have stable interaction signatures?** Partly. Users differ, but the
   differences are largely tied to the repositories they work in.
3. **Can logs reveal what a user knows?** No. Knowledge profiles built from logs did not
   predict reply behavior on a pre-registered replication set.

From these results the report proposes a per-subtask collaboration router and a
simulator-based plan for learning when to ask the user.

**Report:** [`final_report/final_report.pdf`](final_report/final_report.pdf)

## Repository layout

| Folder | Contents | Report section |
|---|---|---|
| `analysis_full/` | Annotation pipeline for SWE-chat: session normalization, compact views, LLM-based phase and autonomy-mode annotation, schema validation, deterministic aggregation. Includes prompts, JSON schemas, version config and the versioned annotations of the 100-session shard. | §3, §4 |
| `outputs/` | Results of the 24-session pilot, the five-user signature study and the CollabSkill cross-domain check (CSV and Markdown). | §5, §6 |
| `analysis_full/profile_feasibility/` | Study 3: code, prompts and pre-registrations for predicting user knowledge from logs. | §7 |
| `knowledge_needs/` | Typed knowledge base for the 448 SWE-bench Verified test tasks: extraction scripts, prompts, taxonomy, and the released item table `releases/knowledge_items_test448_v1.csv`. | §8.3 |
| `mode_prototype/` | Clickable prototype of the collaboration router and its interaction modes (static web page, no build step). | §8.2 |
| `src/`, `app.py`, `tests/` | Streamlit explorer for SWE-chat and CollabSkill, with sampling code and tests. | §4 |
| `final_report/` | LaTeX sources, bibliography, figures, and the scripts that regenerate every figure. | all |
| `tools/build_public_repo.py` | Builds this release from the working project (pseudonymization and exclusions). | — |

`CLAUDE.md` is the research protocol that the annotation pipeline follows: definitions of the
L1–L5 observed autonomy modes, event and intervention taxonomies, and quality checks.

## Data and privacy

- **Raw data is not included.** SWE-chat and CollabSkill must be obtained from their authors.
  Place them under `data/swe-chat/` and `data/collabskill/` to rerun preprocessing.
  Normalized transcripts, raw model responses and run logs are also left out.
- **User and repository ids are pseudonymized.** The five users discussed in the report are
  `U1`–`U5`; all other users are `user_<hash>` and repositories are `repo_<hash>`. The hash
  salt was not saved, so the mapping cannot be reversed from this release.
- Short evidence quotations from the logs remain in the annotation files, so that every label
  can be checked against its evidence.
- The pilot is an interaction-rich sample, not a population sample: no percentage in
  `outputs/` is a SWE-chat-wide estimate.

## Reproducing the report

```bash
python3 -m pip install -r requirements.txt matplotlib
python3 final_report/make_figures.py            # regenerates final_report/figures/
cd final_report/latex && latexmk -pdf main.tex  # rebuilds the report
```

Prototype:

```bash
python3 -m http.server 8771 --directory mode_prototype   # then open http://localhost:8771
```

The prototype screenshots in the report come from `final_report/prototype_figs/shoot.py`
(headless Chrome) and `crop.py`.

Rerunning the annotation requires the raw data and the model CLI configured in
`analysis_full/configs/versions.json`; the entry point is
`analysis_full/scripts/run_sonnet_shard.py`.

## Related code

The ImpossibleBench illustration and the planned simulator experiments build on the
PPP / UserVille code of Sun et al. (2026) and on ImpossibleBench (Zhong et al., 2025).
Those repositories are not redistributed here.

## Acknowledgments

Advised by Graham Neubig, with mentoring from Yueqi Song and Eunsu Kim.

"""Assemble a shareable copy of this project with pseudonymized user and repository ids.

usage (from analyze/):  python3 tools/build_public_repo.py OUT_DIR

What is copied: code, prompts, schemas, configs, versioned annotations and aggregated outputs,
the report sources and figures, the mode prototype, and the released knowledge base.
What is NOT copied: raw SWE-chat / CollabSkill data, normalized transcripts, compact views,
Babel exports, raw model responses (failures/), run logs, intermediate files that quote
transcripts at length, local paths and keys.

Pseudonyms: the five users discussed in the report become U1..U5 (same order as the report).
Every other user id becomes user_<hash>, every repository id repo_<hash>. The hash uses a
random salt that is not saved, so the mapping cannot be reversed from the release.
"""
import csv
import hashlib
import json
import re
import secrets
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]).resolve()
SALT = secrets.token_hex(16)
NAMED = ["U1", "U2", "U3", "U4", "U5"]  # real ids withheld
USER_MAP = {u: f"U{i + 1}" for i, u in enumerate(NAMED)}
REPO_MAP = {}
DROP_COLS = {"transcript_path", "lease_owner", "lease_expires_at", "last_error"}
csv.field_size_limit(sys.maxsize)


def h(x):
    return hashlib.sha256((SALT + x).encode()).hexdigest()[:8]


def user(u):
    if u in (None, "", "nan"):
        return u
    return USER_MAP.setdefault(u, f"user_{h(u)}")


def repo(r):
    if r in (None, "", "nan"):
        return r
    return REPO_MAP.setdefault(r, f"repo_{h(r)}")


# ---- collect every real id first, so free text can be scrubbed too ----
def collect_ids():
    m = ROOT / "analysis_full/manifest.csv"
    with open(m, newline="") as f:
        for row in csv.DictReader(f):
            user(row["user_id"]); repo(row["repo_id"])
    for p in (ROOT / "outputs").glob("*.csv"):
        with open(p, newline="") as f:
            for row in csv.DictReader(f):
                if "user_id" in row: user(row["user_id"])
                if "repo_id" in row: repo(row["repo_id"])


def scrub_text(s):
    if not isinstance(s, str) or not s:
        return s
    for r, a in REPO_MAP.items():
        if "/" in r and r in s:
            s = s.replace(r, a)
    for u, a in USER_MAP.items():
        if len(u) >= 4 and u in s:
            s = re.sub(rf"(?<![\w-]){re.escape(u)}(?![\w-])", a, s)
    s = re.sub(r"<local-path>"']+", "<local-path>", s)
    return s


def anon_record(d):
    out = {}
    for k, v in d.items():
        if k in DROP_COLS:
            continue
        if k == "user_id" or k == "user":
            out[k] = user(v) if isinstance(v, str) else v
        elif k == "repo_id":
            out[k] = repo(v) if isinstance(v, str) else v
        else:
            out[k] = scrub_text(v) if isinstance(v, str) else v
    return out


def copy_csv(src, dst):
    with open(src, newline="") as f:
        rows = list(csv.DictReader(f))
        cols = [c for c in (rows[0].keys() if rows else []) if c not in DROP_COLS]
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(anon_record(r))


def copy_jsonl(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(src) as f, open(dst, "w") as g:
        for line in f:
            if line.strip():
                g.write(json.dumps(anon_record(json.loads(line)), ensure_ascii=False) + "\n")


def copy_text(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(scrub_text(src.read_text()))


def copy_file(src, dst):
    if src.suffix == ".csv":
        copy_csv(src, dst)
    elif src.suffix == ".jsonl":
        copy_jsonl(src, dst)
    elif src.suffix in {".md", ".py", ".json", ".tex", ".bib", ".txt", ".html", ".js", ".css", ".toml"}:
        copy_text(src, dst)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def add(rel, patterns=("*",), exclude=()):
    base = ROOT / rel
    if base.is_file():
        copy_file(base, OUT / rel)
        return
    for pat in patterns:
        for p in sorted(base.rglob(pat)):
            if p.is_dir() or "__pycache__" in p.parts or p.name.startswith("."):
                continue
            r = p.relative_to(ROOT)
            if any(x in str(r) for x in exclude):
                continue
            copy_file(p, OUT / r)


def main():
    if OUT.exists() and any(OUT.iterdir()):
        sys.exit(f"{OUT} is not empty; choose a new folder")
    collect_ids()
    # app and shared code
    for f in ["app.py", "requirements.txt", "CLAUDE.md"]:
        add(f)
    add("src", ("*.py",))
    add("tests", ("*.py",))
    add("mode_prototype")
    # annotation pipeline: code, prompts, schemas, configs, versioned annotations, audits
    add("analysis_full/scripts", ("*.py",))
    add("analysis_full/prompts")
    add("analysis_full/schemas")
    add("analysis_full/configs")
    add("analysis_full/cohorts")
    add("analysis_full/annotations", ("*.jsonl",))
    add("analysis_full/reports", ("*.md",))
    add("analysis_full/manifest.csv")
    # Study 3 (profile feasibility): code, prompts and preregistrations only
    add("analysis_full/profile_feasibility", ("*.py", "*.md"))
    # aggregated outputs of Studies 1-2
    add("outputs", ("*.csv", "*.md"))
    # knowledge base for the simulator
    add("knowledge_needs", ("*.py", "*.md"))
    add("knowledge_needs/releases", ("*.csv",))
    # report
    add("final_report/latex", ("*.tex", "*.bib"))
    add("final_report/figures", ("*.pdf", "*.png"))
    add("final_report/prototype_figs", ("*.py",))
    add("final_report/make_figures.py")
    add("final_report/final_report.pdf")
    add("tools/build_public_repo.py")
    shutil.copy2(ROOT / "tools/public_README.md", OUT / "README.md")
    shutil.copy2(ROOT / "tools/public_gitignore", OUT / ".gitignore")
    # the release already holds pseudonyms, so the figure script must not map real ids again
    mf = OUT / "final_report/make_figures.py"
    t = mf.read_text()
    t = re.sub(r'users = \[[^\]]*\]', 'users = ["U1", "U2", "U3", "U4", "U5"]', t, count=1)
    mf.write_text(t)
    # this script itself lists the real names; the released copy must not
    bp = OUT / "tools/build_public_repo.py"
    t = bp.read_text()
    t = re.sub(r'NAMED = \[[^\]]*\]', 'NAMED = ["U1", "U2", "U3", "U4", "U5"]  # real ids withheld', t, count=1)
    bp.write_text(t)
    leaks = [u for u in NAMED for f in OUT.rglob("*") if f.is_file() and f.suffix in {".py", ".md", ".tex", ".csv", ".jsonl", ".json"}
             and re.search(rf"(?<![\w-]){re.escape(u)}(?![\w-])", f.read_text(errors="ignore"))]
    if leaks:
        sys.exit(f"real user names still present: {sorted(set(leaks))}")
    print(f"users pseudonymized: {len(USER_MAP)}, repos: {len(REPO_MAP)}")
    print("written to", OUT)


if __name__ == "__main__":
    main()

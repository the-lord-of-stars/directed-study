"""Regenerate all report figures from saved project outputs.

Run from the analyze/ folder:  python3 final_report/make_figures.py
"""
import json
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "final_report" / "figures"
OUT.mkdir(parents=True, exist_ok=True)

# Validated categorical slots 1-3 (all-pairs pass); text in neutral inks.
S1, S2, S3 = "#257de0", "#f47230", "#00b894"
TEXT, TEXT2, GRID = "#191919", "#666666", "#e4e4e4"
BLUES = LinearSegmentedColormap.from_list("blues", ["#f2f7fd", "#a9cbf2", "#257de0", "#0b3d7a"])
DIVERGE = LinearSegmentedColormap.from_list("div", ["#257de0", "#f0f0f0", "#f47230"])

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
    "font.size": 9, "axes.edgecolor": "#999999", "axes.labelcolor": TEXT,
    "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.spines.top": False,
    "axes.spines.right": False, "pdf.fonttype": 42,
})
MODES = ["L1", "L2", "L3", "L4", "L5"]


def save(fig, name):
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight")
    fig.savefig(OUT / f"{name}.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def load_jsonl(p):
    return [json.loads(l) for l in open(p)]


# ---------- data ----------
pilot = pd.read_csv(ROOT / "outputs/swe_chat_phase_annotations.csv")
collab = pd.read_csv(ROOT / "outputs/collabskill_phase_annotations.csv")
shard_ph = pd.DataFrame(load_jsonl(ROOT / "analysis_full/annotations/phases.jsonl"))
shard_tr = pd.DataFrame(load_jsonl(ROOT / "analysis_full/annotations/transitions.jsonl"))


def mode_counts(series):
    c = Counter(series)
    return [c.get(m, 0) for m in MODES]


samples = [
    ("SWE-chat pilot (24 sessions)", mode_counts(pilot.observed_autonomy_mode), S1),
    ("SWE-chat shard (100 sessions)", mode_counts(shard_ph.observed_autonomy_mode), S2),
    ("CollabSkill (16 sessions)", mode_counts(collab.observed_autonomy_mode), S3),
]

# ---------- Fig: mode distribution ----------
fig, ax = plt.subplots(figsize=(6.2, 2.6))
x = np.arange(len(MODES))
w = 0.26
for i, (name, counts, color) in enumerate(samples):
    n = sum(counts)
    shares = [100 * c / n for c in counts]
    bars = ax.bar(x + (i - 1) * w, shares, w - 0.03, color=color, label=f"{name}, n={n} phases")
    for b, c in zip(bars, counts):
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.2, str(c),
                ha="center", va="bottom", fontsize=7, color=TEXT2)
ax.set_xticks(x, ["L1\nOperator", "L2\nCollaborator", "L3\nConsultant", "L4\nApprover", "L5\nObserver"])
ax.set_ylabel("Share of labeled phases (%)")
ax.set_ylim(0, 70)
ax.yaxis.grid(True, color=GRID, lw=0.6)
ax.set_axisbelow(True)
ax.legend(frameon=False, fontsize=7.5, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, handlelength=1.2, columnspacing=1.2)
save(fig, "mode_distribution")

# ---------- Fig: transition matrices ----------
def pilot_pairs(df):
    pairs = []
    for _, g in df.sort_values(["session_id", "phase_id"]).groupby("session_id"):
        m = g.observed_autonomy_mode.tolist()
        pairs += list(zip(m[:-1], m[1:]))
    return pairs


def matrix(pairs, labels):
    M = np.zeros((len(labels), len(labels)), int)
    for a, b in pairs:
        if a in labels and b in labels:
            M[labels.index(a), labels.index(b)] += 1
    return M


lab = ["L1", "L2", "L3", "L4"]
mats = [
    ("SWE-chat pilot (24 sessions)", matrix(pilot_pairs(pilot), lab)),
    ("SWE-chat shard (100 sessions)", matrix(list(zip(shard_tr.from_mode, shard_tr.to_mode)), lab)),
]
fig, axes = plt.subplots(1, 2, figsize=(6.2, 2.7))
for ax, (title, M) in zip(axes, mats):
    off = M.copy().astype(float)
    np.fill_diagonal(off, np.nan)
    ax.imshow(off, cmap=BLUES, vmin=0, vmax=np.nanmax(off))
    for i in range(len(lab)):
        for j in range(len(lab)):
            if i == j:
                ax.add_patch(plt.Rectangle((j - .5, i - .5), 1, 1, color="#eeeeee"))
                ax.text(j, i, f"({M[i, j]})", ha="center", va="center", fontsize=7.5, color=TEXT2)
            else:
                v = M[i, j]
                dark = v > 0.55 * np.nanmax(off)
                ax.text(j, i, str(v), ha="center", va="center", fontsize=8.5,
                        color="white" if dark else TEXT)
    ax.set_xticks(range(4), lab)
    ax.set_yticks(range(4), lab)
    ax.set_xlabel("to mode")
    ax.set_ylabel("from mode")
    changes = int(M.sum() - np.trace(M))
    ax.set_title(f"{title}\n{changes} mode changes among L1–L4", fontsize=8.5, color=TEXT)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
fig.text(0.5, -0.03, "Diagonal (gray, in parentheses): adjacent phases with the same mode, i.e. phase boundaries without a mode change.",
         ha="center", fontsize=7, color=TEXT2)
fig.tight_layout()
save(fig, "transition_matrix")

# ---------- Fig: boundary events at mode changes (shard) ----------
ev = Counter(shard_tr[shard_tr.is_mode_transition].boundary_event)
top = ev.most_common(8)
other = sum(ev.values()) - sum(c for _, c in top)
items = top + [("other (pooled)", other)]
fig, ax = plt.subplots(figsize=(4.2, 2.6))
names = [n.replace("_", " ") for n, _ in items][::-1]
vals = [c for _, c in items][::-1]
ax.barh(names, vals, color=S1, height=0.62)
for i, v in enumerate(vals):
    ax.text(v + 0.15, i, str(v), va="center", fontsize=7.5, color=TEXT2)
ax.set_xlabel(f"Mode changes (of {sum(ev.values())}, 100-session shard)")
ax.xaxis.grid(True, color=GRID, lw=0.6)
ax.set_axisbelow(True)
ax.tick_params(axis="y", length=0)
save(fig, "trigger_events")

# ---------- Fig: user signatures ----------
prof = pd.read_csv(ROOT / "outputs/user_behavior_profiles.csv").set_index("user_id")
base = pd.read_csv(ROOT / "outputs/population_baseline.csv").iloc[0]
sig = [("correction", "Correction"), ("failure", "Failure report"), ("rejection", "Rejection"),
       ("approval", "Approval"), ("process_control", "Process control"), ("review_ci", "Review/CI"),
       ("external_evidence", "External evidence"), ("question", "Questions")]
users = ["U1", "U2", "U3", "U4", "U5"]
# Report pseudonyms; real SWE-chat user ids are never printed in figures.
ALIAS = {u: f"U{i + 1}" for i, u in enumerate(users)}
D = np.array([[100 * (prof.loc[u, f"{k}_session_share"] - base[f"{k}_session_share"]) for k, _ in sig] for u in users])
fig, ax = plt.subplots(figsize=(6.2, 2.5))
ax.imshow(D, cmap=DIVERGE, vmin=-60, vmax=60, aspect="auto")
for i in range(len(users)):
    for j in range(len(sig)):
        v = D[i, j]
        ax.text(j, i, f"{v:+.0f}", ha="center", va="center", fontsize=8,
                color="white" if abs(v) > 50 else TEXT)
ax.set_xticks(range(len(sig)), [s for _, s in sig], rotation=25, ha="right")
ax.set_yticks(range(len(users)),
              [f"{ALIAS[u]} ({int(prof.loc[u, 'eligible_sessions'])} s., {int(prof.loc[u, 'repos'])} repo{'s' if prof.loc[u, 'repos'] > 1 else ''})" for u in users])
ax.tick_params(length=0)
for s in ax.spines.values():
    s.set_visible(False)
ax.set_title("Session share minus population base rate (percentage points; population n = 3,042 sessions)",
             fontsize=8, color=TEXT2, loc="left")
save(fig, "user_signatures")

# ---------- Fig: knowledge types ----------
kt = [("Observation", 1108), ("Reproduction", 574), ("Fix idea", 571), ("Intent", 509),
      ("Code structure", 479), ("Root cause", 453), ("Environment", 437), ("Condition", 389), ("Domain", 292)]
total = sum(v for _, v in kt)
fig, ax = plt.subplots(figsize=(4.2, 2.6))
ax.barh([k for k, _ in kt][::-1], [v for _, v in kt][::-1], color=S1, height=0.62)
for i, (_, v) in enumerate(kt[::-1]):
    ax.text(v + 15, i, f"{v} ({100 * v / total:.1f}%)", va="center", fontsize=7.5, color=TEXT2)
ax.set_xlim(0, 1450)
ax.set_xlabel(f"Knowledge items from issue text and hints (n = {total:,})")
ax.xaxis.grid(True, color=GRID, lw=0.6)
ax.set_axisbelow(True)
ax.tick_params(axis="y", length=0)
save(fig, "knowledge_types")

# ---------- Fig: replication ----------
def fisher_ci(r, n):
    z, se = np.arctanh(r), 1 / np.sqrt(n - 3)
    return np.tanh(z - 1.96 * se), np.tanh(z + 1.96 * se)

lo, hi = fisher_ci(0.40, 34)
rows = [("Initial cohort (n = 34 users)", 0.40, lo, hi, S1),
        ("Pre-registered replication\n(n = 39 held-out users)", 0.00, -0.36, 0.37, S2)]
fig, ax = plt.subplots(figsize=(4.6, 1.6))
for i, (name, r, a, b, c) in enumerate(rows):
    y = len(rows) - 1 - i
    ax.plot([a, b], [y, y], color=c, lw=2)
    ax.plot(r, y, "o", color=c, ms=7, mec="white", mew=1.5)
    ax.text(b + 0.04, y, f"ρ = {r:.2f}", va="center", fontsize=8, color=TEXT)
ax.axvline(0, color="#999999", lw=0.8, ls="--")
ax.set_yticks(range(len(rows)), [r[0] for r in rows][::-1])
ax.set_xlim(-0.6, 1.0)
ax.set_ylim(-0.6, 1.6)
ax.set_xlabel("Spearman ρ, predicted vs. observed reply behavior (95% CI)")
ax.tick_params(axis="y", length=0)
ax.spines["left"].set_visible(False)
save(fig, "replication")

print("figures written to", OUT)

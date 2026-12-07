"""Pre-registered sequential-update test (see PREREGISTRATION_sequential.md). Predictions for item t use only items before t."""
import json, sys, numpy as np, pandas as pd
D = 'analysis_full/profile_feasibility/catpilot/'; rng = np.random.default_rng(0)
K4 = ['requirement_fact','technical_decision','environment_access','domain_expertise']
it = pd.read_csv(D + 'items.csv'); L = pd.DataFrame([json.loads(l) for l in open(D + 'labels.jsonl')]); L = L[L.pass_id == 'A'].drop_duplicates('item_id').set_index('item_id')
d = it.set_index('item_id').join(L[['category','outcome']], how='inner').reset_index(); d['y'] = (d.outcome == 'adequate').astype(float)
ss = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','created_at','user_persona']).dropna(subset=['user_id'])
ss['created_at'] = pd.to_datetime(ss.created_at, utc=True); ss = ss.sort_values(['user_id','created_at'])
ss['prev_persona'] = ss.groupby('user_id').user_persona.shift(1)  # persona of the most recent EARLIER session
d = d.merge(ss[['session_id','prev_persona']], on='session_id', how='left')
print(f'labelled items {len(d)}/{len(it)}, users {d.user_id.nunique()}')
def run(pop_name, df, S=4, LAM=3, draws=20):
    df = df.sort_values(['user_id','user_rank']); users = df.user_id.unique(); seqs = {u: df[df.user_id == u].reset_index(drop=True) for u in users}
    glob = {u: df[df.user_id != u].y.mean() for u in users}
    pers = {u: df[df.user_id != u].groupby('prev_persona').y.agg(['mean','size']) for u in users}
    clip = lambda p: np.clip(p, 0.01, 0.99)
    rows = []
    for u in users:
        g = seqs[u]; ys = g.y.values; cats = g.category.values; n = len(g)
        if n < 7: continue
        out = {k: [] for k in ['M0','M1','M2','M3','M4','M5']}; yy = []; donors = [v for w, v in seqs.items() if w != u and len(v) >= n]
        dsel = [donors[i].y.values for i in rng.integers(0, len(donors), draws)] if donors else []
        for t in range(2, n):  # predict from the 3rd item on
            hist = ys[:t]; p0 = glob[u]; pp = g.prev_persona[t]; pt = pers[u]
            p1 = pt.loc[pp, 'mean'] if (isinstance(pp, str) and pp in pt.index and pt.loc[pp, 'size'] >= 20) else p0
            m2 = (S * p0 + hist.sum()) / (S + t); m3 = (S * p1 + hist.sum()) / (S + t)
            hc = hist[cats[:t] == cats[t]]; m4 = (LAM * m2 + hc.sum()) / (LAM + len(hc))
            m5 = np.mean([(S * p0 + dy[:t].sum()) / (S + t) for dy in dsel]) if dsel else np.nan
            for k, v in zip(out, [p0, p1, m2, m3, m4, m5]): out[k].append(v)
            yy.append(ys[t])
        yy = np.array(yy); r = dict(user_id=u, n_pred=len(yy))
        for k, v in out.items():
            v = clip(np.array(v)); r[k + '_ll'] = float(np.mean(-(yy * np.log(v) + (1 - yy) * np.log(1 - v)))); r[k + '_br'] = float(np.mean((v - yy) ** 2))
        rows.append(r)
    R = pd.DataFrame(rows).dropna(); print(f'\n##### {pop_name} | S={S} LAM={LAM} | users {len(R)} | predicted items {int(R.n_pred.sum())} | base rate {df.y.mean():.2f}')
    print('mean per-user log loss :', {k: round(R[k + '_ll'].mean(), 4) for k in ['M0','M1','M2','M3','M4','M5']}); print('mean per-user Brier    :', {k: round(R[k + '_br'].mean(), 4) for k in ['M0','M1','M2','M3','M4','M5']})
    def cmp(a, b, name, met='ll'):
        diff = (R[a + '_' + met] - R[b + '_' + met]).values; bs = [diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(2000)]
        print(f'  {name:42s} [{met}] mean diff {diff.mean():+.4f}  95%CI [{np.percentile(bs,2.5):+.4f},{np.percentile(bs,97.5):+.4f}]  users better {np.mean(diff < 0):.2f}')
    for met in ('ll','br'):
        cmp('M2','M1','HA  M2 - M1 (dynamic vs static persona)', met); cmp('M2','M5','HB  M2 - M5 (own vs other user history)', met)
        cmp('M3','M2','HC  M3 - M2 (persona prior vs flat prior)', met); cmp('M4','M2','HD  M4 - M2 (category-specific vs overall)', met); cmp('M2','M0','    M2 - M0 (dynamic vs global prior)', met)
prim = d[d.category.isin(K4)]
run('PRIMARY: knowledge-category items', prim)
for S in (2, 8): run('PRIMARY sensitivity', prim, S=S)
run('SECONDARY: all items', d)

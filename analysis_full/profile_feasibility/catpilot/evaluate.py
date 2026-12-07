import json, os, numpy as np, pandas as pd
from scipy.stats import spearmanr
D = 'analysis_full/profile_feasibility/catpilot/'; rng = np.random.default_rng(0)
it = pd.read_csv(D + 'items.csv'); L = pd.DataFrame([json.loads(l) for l in open(D + 'labels.jsonl')])
fails = sum(1 for _ in open(D + 'failures.jsonl')) if os.path.exists(D + 'failures.jsonl') else 0
A = L[L.pass_id == 'A'].drop_duplicates('item_id').set_index('item_id'); B = L[L.pass_id == 'B'].drop_duplicates('item_id').set_index('item_id')
d = it.set_index('item_id').join(A[['category','outcome','confidence','evidence']], how='inner'); print(f'items labelled (pass A) {len(d)}/{len(it)} | failed batches {fails} | users {d.user_id.nunique()}')
def kappa(x, y):
    cats = sorted(set(x) | set(y)); n = len(x); po = np.mean([a == b for a, b in zip(x, y)])
    pe = sum((sum(a == c for a in x) / n) * (sum(b == c for b in y) / n) for c in cats); return po, (po - pe) / (1 - pe) if pe < 1 else np.nan
j = A.join(B, lsuffix='_a', rsuffix='_b', how='inner'); print(f'\n== C1 two-pass agreement on {len(j)} shared items')
for f in ['category','outcome']: po, k = kappa(list(j[f + '_a']), list(j[f + '_b'])); print(f'  {f:9s} exact agreement {po:.2f} | kappa {k:.2f}')
print('\n== C2 category distribution and outcomes (denominator: labelled items)')
print(d.category.value_counts().to_dict()); ct = pd.crosstab(d.category, d.outcome); ct['n'] = ct.sum(axis=1); print(ct.to_string()); print('outcome share overall:', d.outcome.value_counts(normalize=True).round(3).to_dict())
print('confidence:', d.confidence.value_counts().to_dict())
d['adequate'] = (d.outcome == 'adequate').astype(float); K = ['requirement_fact','technical_decision','environment_access','domain_expertise']
print('\n== C3 between-user variation of adequate-rate within category (users with >=5 items in category)')
for k in K:
    g = d[d.category == k]; cnt = g.groupby('user_id').size(); g = g[g.user_id.isin(cnt[cnt >= 5].index)]
    if g.user_id.nunique() < 5: print(f'  {k:19s} too few users ({g.user_id.nunique()})'); continue
    obs = g.groupby('user_id').adequate.mean().var(); perm = [g.assign(user_id=rng.permutation(g.user_id.values)).groupby('user_id').adequate.mean().var() for _ in range(2000)]
    print(f'  {k:19s} users={g.user_id.nunique():2d} items={len(g):3d} adequate={g.adequate.mean():.2f} between-user var={obs:.4f} perm_p={(np.sum(np.array(perm) >= obs) + 1) / 2001:.3f}')
print('\n== C4 stability: per-user adequate rate, first half vs second half of the sampled timeline (users with >=3 items per half in category)')
d['half'] = np.where(d.user_rank < 12.5, 'first', 'second')
for k in K + ['ALL_non_confirmation']:
    g = d[d.category.isin(K)] if k == 'ALL_non_confirmation' else d[d.category == k]
    p = g.groupby(['user_id','half']).adequate.agg(['mean','size']).unstack(); p = p[(p['size']['first'] >= 3) & (p['size']['second'] >= 3)]
    if len(p) < 6: print(f'  {k:19s} too few users ({len(p)})'); continue
    r = spearmanr(p['mean']['first'], p['mean']['second'])[0]; print(f'  {k:19s} users={len(p):2d} spearman(first,second)={r:+.2f}')
rv = d.reset_index().sample(frac=1, random_state=1).groupby('category').head(12)
rv[['item_id','user_id','category','outcome','confidence','evidence','q','r']].assign(human_category_ok='', human_outcome_ok='').to_csv(D + 'review_package.csv', index=False); print('\nwrote review_package.csv', len(rv))

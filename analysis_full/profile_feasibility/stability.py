"""Within-user vs between-user stability of AskUserQuestion response profiles.
Denominator: valid AskUserQuestion calls (outcome in answered/declined) with known user_id."""
import numpy as np, pandas as pd
rng = np.random.default_rng(0)
a = pd.read_csv('analysis_full/profile_feasibility/asks.csv')
a = a[a.outcome.isin(['answered','declined']) & a.user_id.notna()].copy()
a['declined'] = (a.outcome == 'declined').astype(float)
a['rec'] = np.where(a.outcome == 'answered', a.n_recommended / a.n_q.clip(lower=1), np.nan)
a['custom'] = np.where((a.outcome == 'answered') & a.n_custom.notna(), a.n_custom / a.n_q.clip(lower=1), np.nan)
a['multi_q'] = (a.n_q > 1).astype(float)
a = a.sort_values(['user_id','created_at','turn_number'])
FEATS = ['declined','rec','custom']

def prof(g): return g[FEATS].mean()
def run(minn):
    n = a.groupby('user_id').size(); users = n[n >= minn].index
    if len(users) < 4: return None
    early, late, even, odd = {}, {}, {}, {}
    for u in users:
        g = a[a.user_id == u]; h = len(g)//2
        early[u], late[u] = prof(g.iloc[:h]), prof(g.iloc[h:])
        even[u], odd[u] = prof(g.iloc[::2]), prof(g.iloc[1::2])
    out = {}
    for name, (A, B) in {'early_vs_late': (early, late), 'odd_vs_even': (even, odd)}.items():
        MA, MB = pd.DataFrame(A).T, pd.DataFrame(B).T
        keep = MA.columns[(MA.notna().all() & MB.notna().all())]  # drop features undefined somewhere
        MA, MB = MA[keep], MB[keep]
        allm = pd.concat([MA, MB]); sd = allm.std().replace(0, 1); MA, MB = (MA-allm.mean())/sd, (MB-allm.mean())/sd
        D = np.linalg.norm(MA.values[:, None, :] - MB.values[None, :, :], axis=2)
        k = len(users); hit = (D.argmin(1) == np.arange(k)).mean()
        within = np.diag(D).mean(); between = (D.sum() - np.trace(D)) / (k*k - k)
        perm = [ (D.argmin(1) == rng.permutation(k)).mean() for _ in range(2000)]
        out[name] = dict(users=k, feats=list(keep), id_acc=round(hit,3), chance=round(1/k,3),
                         perm_p=round((np.sum(np.array(perm) >= hit)+1)/2001,4),
                         within_dist=round(within,2), between_dist=round(between,2))
    return out
for m in (10, 15, 20):
    print('min valid asks per user =', m); print(run(m))
u = a.groupby('user_id').agg(n=('outcome','size'), repos=('repo_id','nunique'), declined=('declined','mean'), rec=('rec','mean'), custom=('custom','mean'))
pd.set_option('display.width',200)
print(u[u.n >= 15].sort_values('n', ascending=False).round(2))
u.to_csv('analysis_full/profile_feasibility/user_ask_profiles.csv')

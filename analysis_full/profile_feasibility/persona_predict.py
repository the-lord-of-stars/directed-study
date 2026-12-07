"""Do EARLY-session personas predict LATER-session ask-response behavior? (user-level, temporal split)
Profile = share of early sessions labelled Expert Nitpicker (minus Vague Requester). Behavior measured only on later sessions."""
import numpy as np, pandas as pd
from scipy.stats import spearmanr
rng = np.random.default_rng(0)
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','repo_id','created_at','user_persona']).dropna(subset=['user_id','user_persona'])
s['created_at'] = pd.to_datetime(s.created_at, utc=True)
s = s.sort_values(['user_id','created_at'])
s['rank'] = s.groupby('user_id').cumcount() / s.groupby('user_id').user_persona.transform('size')
s['half'] = np.where(s['rank'] < 0.5, 'early', 'late')
t = pd.read_csv('analysis_full/profile_feasibility/text_asks.csv').drop(columns=['user_id','repo_id','created_at']).merge(s[['session_id','user_id','half','repo_id']], on='session_id')
a = pd.read_csv('analysis_full/profile_feasibility/asks.csv')
a = a[a.outcome.isin(['answered','declined'])].drop(columns=['user_id','repo_id']).merge(s[['session_id','user_id','half','repo_id']], on='session_id')
a['override'] = (a.n_custom.fillna(0) > 0).astype(float); a['declined'] = (a.outcome == 'declined').astype(float)
t['log_len'] = np.log1p(t.reply_len)
prof = s[s.half == 'early'].groupby('user_id').agg(n_early=('user_persona','size'),
    expert=('user_persona', lambda v: (v == 'Expert Nitpicker').mean()), vague=('user_persona', lambda v: (v == 'Vague Requester').mean()))
prof['score'] = prof.expert - prof.vague
def beh(df, col, half, minn):
    g = df[df.half == half].groupby('user_id')[col].agg(['mean','size']); return g[g['size'] >= minn]['mean']
def test(name, df, col, minn, minearly=3):
    late, early = beh(df, col, 'late', minn), beh(df, col, 'early', minn)
    P = prof[prof.n_early >= minearly]
    j = pd.concat([P.score, late.rename('late'), early.rename('early_beh')], axis=1, join='inner').dropna(subset=['score','late'])
    if len(j) < 8: print(name, 'too few users', len(j)); return
    rho, _ = spearmanr(j.score, j.late)
    perm = [spearmanr(j.score, rng.permutation(j.late.values))[0] for _ in range(2000)]
    p = (np.sum(np.abs(perm) >= abs(rho)) + 1) / 2001
    jj = j.dropna(subset=['early_beh'])
    r2 = spearmanr(jj.early_beh, jj.late)[0] if len(jj) >= 8 else np.nan
    # partial: persona score vs late behavior after removing own early behavior (rank residuals)
    pr = np.nan
    if len(jj) >= 8:
        rk = jj.rank(); res = lambda y: y - np.polyval(np.polyfit(rk.early_beh, y, 1), rk.early_beh)
        pr = spearmanr(res(rk.score), res(rk.late))[0]
    print(f'{name:34s} users={len(j):3d} rho(persona,late)={rho:+.2f} perm_p={p:.3f} | rho(own early beh,late)={r2:+.2f} (n={len(jj)}) | partial persona|early={pr:+.2f}')
test('text reply length (log)', t, 'log_len', 8)
test('tool override rate', a, 'override', 5)
test('tool decline rate', a, 'declined', 5)
test('text reply length, >=15 asks', t, 'log_len', 15)
print('profile users', len(prof), ' with >=3 early sessions', (prof.n_early >= 3).sum())

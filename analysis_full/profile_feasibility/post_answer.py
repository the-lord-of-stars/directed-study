"""Post-answer pushback after AskUserQuestion. Observational association only.
Uses dataset-provided prompt_pushback labels. Denominator: answered asks with known user, k following human prompts."""
import numpy as np, pandas as pd
rng = np.random.default_rng(0)
a = pd.read_csv('analysis_full/profile_feasibility/asks.csv')
a = a[(a.outcome == 'answered') & a.user_id.notna()].copy()
c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_number','turn_type','content','prompt_pushback'])
p = c[c.turn_type == 'user_prompt'].drop_duplicates(['session_id','turn_number']).copy()
p = p[~p.content.fillna('').str.startswith(('[Request interrupted','Base directory for this skill','<'))]
p['push'] = p.prompt_pushback.isin(['correction','rejection','takeover']).astype(float)
p = p.sort_values(['session_id','turn_number'])
by = {s: g for s, g in p.groupby('session_id')}
K = 3
rows = []
for r in a.itertuples():
    g = by.get(r.session_id)
    if g is None: continue
    nxt = g[g.turn_number > r.turn_number_res].head(K)
    if len(nxt) == 0: continue
    rows.append(dict(user_id=r.user_id, repo_id=r.repo_id, session_id=r.session_id, n_q=r.n_q,
        atype=('override' if (r.n_custom or 0) > 0 else 'follow_rec' if r.n_recommended > 0 else 'other_option'),
        push1=nxt.push.iloc[0], pushk=nxt.push.max(), n_next=len(nxt)))
d = pd.DataFrame(rows)
base = p.merge(a[['session_id','user_id']].drop_duplicates(), on='session_id').groupby('user_id').push.mean().rename('base_push')
d = d.join(base, on='user_id')
print('answered asks with follow-up prompts:', len(d), 'users', d.user_id.nunique())
print('overall: next-prompt pushback %.3f | any pushback in next %d %.3f | baseline prompt pushback (same users) %.3f' % (d.push1.mean(), K, d.pushk.mean(), d.base_push.mean()))
print(d.groupby('atype').agg(n=('push1','size'), push1=('push1','mean'), pushk=('pushk','mean')).round(3))
u = d.groupby('user_id').agg(n=('push1','size'), push1=('push1','mean'), pushk=('pushk','mean'), base=('base_push','first'), repos=('repo_id','nunique'))
u = u[u.n >= 15].sort_values('n', ascending=False)
# bootstrap CI clustered by session for per-user push1
def ci(g):
    ss = g.session_id.unique(); bs = []
    for _ in range(500):
        pick = rng.choice(ss, len(ss)); bs.append(pd.concat([g[g.session_id == s] for s in pick]).push1.mean())
    return pd.Series(np.percentile(bs, [2.5, 97.5]), index=['lo','hi'])
u = u.join(pd.DataFrame({x: ci(d[d.user_id == x]) for x in u.index}).T)
print(u.round(2)); u.to_csv('analysis_full/profile_feasibility/post_answer_by_user.csv')
# between-user heterogeneity: permutation of user labels on push1
obs = d[d.user_id.isin(u.index)].groupby('user_id').push1.mean().var()
dd = d[d.user_id.isin(u.index)]; perm = [dd.assign(user_id=rng.permutation(dd.user_id.values)).groupby('user_id').push1.mean().var() for _ in range(2000)]
print('between-user variance of post-answer pushback: obs %.4f, permutation p=%.4f' % (obs, (np.sum(np.array(perm) >= obs)+1)/2001))

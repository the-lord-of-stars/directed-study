"""Pre-registered replication (see llm/PREREGISTRATION_replication.md): H1 tech_ref, H2 log_len; one-sided permutation tests.
Discovery = first 34 scored users; replication = the rest."""
import json, re, numpy as np, pandas as pd
from scipy.stats import spearmanr
rng = np.random.default_rng(0)
rows = [json.loads(l) for l in open('analysis_full/profile_feasibility/llm/expertise_scores.jsonl')]
sc = pd.DataFrame(rows).set_index('user_id'); sc['cohort'] = ['discovery'] * 34 + ['replication'] * (len(sc) - 34)
sc = sc[sc.confidence != 'Insufficient evidence'].dropna(subset=['overall_expertise'])
sc['composite'] = sc[['overall_expertise','technical_specificity','terminology_accuracy','self_sufficiency']].mean(axis=1)
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','repo_id','created_at']).dropna(subset=['user_id'])
s['created_at'] = pd.to_datetime(s.created_at, utc=True); s = s.sort_values(['user_id','created_at'])
s['rank'] = s.groupby('user_id').cumcount() / s.groupby('user_id').user_id.transform('size'); s['half'] = np.where(s['rank'] < 0.5, 'early', 'late')
c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_number','turn_type','content','prompt_intent','prompt_pushback'])
p = c[c.turn_type == 'user_prompt'].drop_duplicates(['session_id','turn_number'])
SYS = ('[Request interrupted','Base directory for this skill','<','Caveat:','This session is being continued')
p = p[p.content.fillna('').str.strip().ne('') & ~p.content.fillna('').str.startswith(SYS)].merge(s[['session_id','user_id','half']], on='session_id')
TECH = re.compile(r'`|/[\w.-]+/|\.\w{1,4}\b|\b[a-z]+_[a-z_]+\b|\b[a-z]+[A-Z]\w+\b|\(\)'); t = p.content.fillna('')
p['log_len'] = np.log1p(t.str.len()); p['tech_ref'] = t.str.contains(TECH).astype(float)
p['pushback'] = p.prompt_pushback.isin(['correction','rejection']).astype(float); p['failure'] = (p.prompt_pushback == 'failure_report').astype(float)
p['understand'] = (p.prompt_intent == 'understand').astype(float); p['qmark'] = t.str.contains(r'\?').astype(float)
B = ['tech_ref','log_len','pushback','failure','understand','qmark']
cnt = p.groupby(['user_id','half']).size().unstack(fill_value=0)
L = p[p.half == 'late'].groupby('user_id')[B].mean(); L = L[cnt.late.reindex(L.index) >= 30]
E = p[p.half == 'early'].groupby('user_id')[B].mean()
def run(name, users, bs_list):
    print(f'== {name}: {len(users)} users')
    for b in bs_list:
        j = pd.concat([sc.composite, L[b].rename('late'), E[b].rename('early')], axis=1, join='inner').loc[lambda d: d.index.isin(users)].dropna(subset=['composite','late'])
        rho = spearmanr(j.composite, j.late)[0]; perm = np.array([spearmanr(j.composite, rng.permutation(j.late.values))[0] for _ in range(5000)])
        p1 = (np.sum(perm >= rho) + 1) / 5001
        bs = [spearmanr(*(lambda x: (x.composite, x.late))(j.sample(len(j), replace=True, random_state=int(rng.integers(1e9)))))[0] for _ in range(1500)]
        jj = j.dropna(subset=['early']); rk = jj.rank(); res = lambda y: y - np.polyval(np.polyfit(rk.early, y, 1), rk.early)
        print(f'  {b:10s} n={len(j):2d} rho={rho:+.2f} CI[{np.nanpercentile(bs,2.5):+.2f},{np.nanpercentile(bs,97.5):+.2f}] one-sided p={p1:.3f} | own-early rho={spearmanr(jj.early,jj.late)[0]:+.2f} partial={spearmanr(res(rk.composite),res(rk.late))[0]:+.2f}')
print('scored', len(sc), sc.cohort.value_counts().to_dict(), 'confidence', sc.confidence.value_counts().to_dict(), 'mean expertise', sc.groupby('cohort').overall_expertise.mean().round(2).to_dict())
run('REPLICATION (pre-specified H1,H2)', sc.index[sc.cohort == 'replication'], ['tech_ref','log_len'])
run('REPLICATION exploratory', sc.index[sc.cohort == 'replication'], ['pushback','failure','understand','qmark'])
run('POOLED discovery+replication', sc.index, ['tech_ref','log_len','pushback','failure','understand','qmark'])

"""Prompt-level (not ask-level) test: do EARLY LLM expertise scores predict LATER prompt behaviour? Observational association only.
Behaviours per late-half human prompt: log length, technical referencing, pushback(correction|rejection), failure_report, intent=understand, question mark."""
import json, re, numpy as np, pandas as pd
from scipy.stats import spearmanr
rng = np.random.default_rng(0)
sc = pd.DataFrame([json.loads(l) for l in open('analysis_full/profile_feasibility/llm/expertise_scores.jsonl')]).set_index('user_id')
sc = sc[sc.confidence != 'Insufficient evidence'].dropna(subset=['overall_expertise'])
sc['composite'] = sc[['overall_expertise','technical_specificity','terminology_accuracy','self_sufficiency']].mean(axis=1)
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','repo_id','created_at']).dropna(subset=['user_id'])
s['created_at'] = pd.to_datetime(s.created_at, utc=True); s = s.sort_values(['user_id','created_at'])
s['rank'] = s.groupby('user_id').cumcount() / s.groupby('user_id').user_id.transform('size'); s['half'] = np.where(s['rank'] < 0.5, 'early', 'late')
c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_number','turn_type','content','prompt_intent','prompt_pushback'])
p = c[c.turn_type == 'user_prompt'].drop_duplicates(['session_id','turn_number'])
SYS = ('[Request interrupted','Base directory for this skill','<','Caveat:','This session is being continued')
p = p[p.content.fillna('').str.strip().ne('') & ~p.content.fillna('').str.startswith(SYS)].merge(s[['session_id','user_id','half','repo_id']], on='session_id')
TECH = re.compile(r'`|/[\w.-]+/|\.\w{1,4}\b|\b[a-z]+_[a-z_]+\b|\b[a-z]+[A-Z]\w+\b|\(\)')
t = p.content.fillna('')
p['log_len'] = np.log1p(t.str.len()); p['tech_ref'] = t.str.contains(TECH).astype(float)
p['pushback'] = p.prompt_pushback.isin(['correction','rejection']).astype(float); p['failure'] = (p.prompt_pushback == 'failure_report').astype(float)
p['understand'] = (p.prompt_intent == 'understand').astype(float); p['qmark'] = t.str.contains(r'\?').astype(float)
B = ['log_len','tech_ref','pushback','failure','understand','qmark']
cnt = p.groupby(['user_id','half']).size().unstack(fill_value=0)
print('users with >=30 late prompts:', (cnt.late >= 30).sum(), '| scored users with >=30 late prompts:', sc.index.isin(cnt.index[cnt.late >= 30]).sum())
print('users overall with >=5 early & >=30 late prompts (candidates to extend LLM scoring):', ((cnt.early >= 5) & (cnt.late >= 30)).sum(), ' of which not yet scored:', (((cnt.early >= 5) & (cnt.late >= 30)) & ~cnt.index.isin(sc.index)).sum())
beh = p.groupby(['user_id','half'])[B].mean().join(cnt.stack().rename('n'), on=['user_id','half'])
L = beh.xs('late', level='half'); E = beh.xs('early', level='half'); L = L[L.n >= 30]; E = E[E.n >= 10]
print(f'{"behaviour":12s}{"n":>4s}{"rho":>7s}{"95% CI":>16s}{"perm_p":>8s} | own-early->late rho | partial')
for b in B:
    j = pd.concat([sc.composite, L[b].rename('late'), E[b].rename('early')], axis=1, join='inner').dropna(subset=['composite','late'])
    rho = spearmanr(j.composite, j.late)[0]; perm = [spearmanr(j.composite, rng.permutation(j.late.values))[0] for _ in range(5000)]
    pv = (np.sum(np.abs(perm) >= abs(rho)) + 1) / 5001
    bs = [spearmanr(*(lambda x: (x.composite, x.late))(j.sample(len(j), replace=True, random_state=int(rng.integers(1e9)))))[0] for _ in range(1500)]
    jj = j.dropna(subset=['early']); r2 = spearmanr(jj.early, jj.late)[0]; rk = jj.rank()
    res = lambda y: y - np.polyval(np.polyfit(rk.early, y, 1), rk.early); pr = spearmanr(res(rk.composite), res(rk.late))[0]
    print(f'{b:12s}{len(j):4d}{rho:+7.2f}  [{np.nanpercentile(bs,2.5):+.2f},{np.nanpercentile(bs,97.5):+.2f}]{pv:8.3f} |        {r2:+.2f}        | {pr:+.2f}')

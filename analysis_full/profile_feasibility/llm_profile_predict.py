"""Does an LLM expertise profile built from EARLY spontaneous prompts predict LATER ask-response behavior?
Behavior (late half only): log reply length and technical-referent rate on text-question replies; tool override rate."""
import json, re, numpy as np, pandas as pd
from scipy.stats import spearmanr
rng = np.random.default_rng(0)
sc = pd.DataFrame([json.loads(l) for l in open('analysis_full/profile_feasibility/llm/expertise_scores.jsonl')]).set_index('user_id')
sc = sc[sc.confidence != 'Insufficient evidence'].dropna(subset=['overall_expertise'])
sc['composite'] = sc[['overall_expertise','technical_specificity','terminology_accuracy','self_sufficiency']].mean(axis=1)
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','repo_id','created_at']).dropna(subset=['user_id'])
s['created_at'] = pd.to_datetime(s.created_at, utc=True); s = s.sort_values(['user_id','created_at'])
s['rank'] = s.groupby('user_id').cumcount() / s.groupby('user_id').user_id.transform('size'); s['half'] = np.where(s['rank'] < 0.5, 'early', 'late')
t = pd.read_csv('analysis_full/profile_feasibility/text_asks.csv').drop(columns=['user_id','repo_id','created_at']).merge(s[['session_id','user_id','half']], on='session_id')
TECH = re.compile(r'`|/[\w.-]+/|\.\w{1,4}\b|\b[a-z]+_[a-z_]+\b|\b[a-z]+[A-Z]\w+\b|\(\)')
t['log_len'] = np.log1p(t.reply_len); t['tech_ref'] = t.reply.fillna('').str.contains(TECH).astype(float)
a = pd.read_csv('analysis_full/profile_feasibility/asks.csv'); a = a[a.outcome.isin(['answered','declined'])].drop(columns=['user_id','repo_id']).merge(s[['session_id','user_id','half']], on='session_id')
a['override'] = (a.n_custom.fillna(0) > 0).astype(float)
def agg(df, col, half, minn):
    g = df[df.half == half].groupby('user_id')[col].agg(['mean','size']); return g[g['size'] >= minn]['mean']
print('scored users', len(sc)); print(sc[['overall_expertise','technical_specificity','terminology_accuracy','self_sufficiency']].describe().loc[['mean','std','min','max']].round(2))
print('confidence:', sc.confidence.value_counts().to_dict())
print('inter-item Spearman (overall vs spec/term/self):', [round(spearmanr(sc.overall_expertise, sc[c])[0], 2) for c in ['technical_specificity','terminology_accuracy','self_sufficiency']])
def test(name, df, col, minn):
    late, early = agg(df, col, 'late', minn), agg(df, col, 'early', minn)
    j = pd.concat([sc.composite, late.rename('late'), early.rename('early_beh')], axis=1, join='inner').dropna(subset=['composite','late'])
    if len(j) < 8: print(name, 'too few', len(j)); return
    rho = spearmanr(j.composite, j.late)[0]
    perm = [spearmanr(j.composite, rng.permutation(j.late.values))[0] for _ in range(5000)]; p = (np.sum(np.abs(perm) >= abs(rho)) + 1) / 5001
    bs = []
    for _ in range(2000):
        b = j.sample(len(j), replace=True, random_state=int(rng.integers(1e9)))
        if b.composite.nunique() > 1 and b.late.nunique() > 1: bs.append(spearmanr(b.composite, b.late)[0])
    jj = j.dropna(subset=['early_beh']); pr = np.nan
    if len(jj) >= 8:
        rk = jj.rank(); res = lambda y: y - np.polyval(np.polyfit(rk.early_beh, y, 1), rk.early_beh); pr = spearmanr(res(rk.composite), res(rk.late))[0]
    print(f'{name:28s} n={len(j):2d} rho={rho:+.2f} 95%CI[{np.percentile(bs,2.5):+.2f},{np.percentile(bs,97.5):+.2f}] perm_p={p:.3f} | own-early->late rho={spearmanr(jj.early_beh,jj.late)[0] if len(jj)>=8 else float("nan"):+.2f} | partial={pr:+.2f}')
for minn in (8, 15):
    print(f'-- min late asks per user = {minn}')
    test('text reply log-length', t, 'log_len', minn); test('text reply tech-referent rate', t, 'tech_ref', minn)
test('tool override rate', a, 'override', 5)
sc.to_csv('analysis_full/profile_feasibility/llm/expertise_scores_flat.csv')

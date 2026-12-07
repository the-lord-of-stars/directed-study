"""Build per-user EARLY-half spontaneous prompts (excluding replies to agent questions) for LLM expertise scoring."""
import json, re, numpy as np, pandas as pd
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','repo_id','created_at']).dropna(subset=['user_id'])
s['created_at'] = pd.to_datetime(s.created_at, utc=True); s = s.sort_values(['user_id','created_at'])
s['rank'] = s.groupby('user_id').cumcount() / s.groupby('user_id').user_id.transform('size')
s['half'] = np.where(s['rank'] < 0.5, 'early', 'late')
t = pd.read_csv('analysis_full/profile_feasibility/text_asks.csv').drop(columns=['user_id','repo_id','created_at']).merge(s[['session_id','user_id','half']], on='session_id')
late = t[t.half == 'late'].groupby('user_id').size(); users = late[late >= 8].index
early_n = s[s.half == 'early'].groupby('user_id').size(); users = [u for u in users if early_n.get(u, 0) >= 3]
c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_number','turn_type','content'])
c = c[c.turn_type.isin(['user_prompt','assistant_response'])].drop_duplicates(['session_id','turn_number','turn_type'])
early_sess = s[(s.half == 'early') & s.user_id.isin(users)]
c = c[c.session_id.isin(early_sess.session_id)].sort_values(['session_id','turn_number'])
SYS = ('[Request interrupted','Base directory for this skill','<','Caveat:','This session is being continued')
rng = np.random.default_rng(0); out = {}
for sid, g in c.groupby('session_id'):
    prev_q = False; keep = []
    for tt, tx, tn in zip(g.turn_type, g.content.fillna(''), g.turn_number):
        if tt == 'assistant_response': prev_q = bool(re.search(r'\?\s*$', tx.strip())); continue
        r = tx.strip()
        if r and not r.startswith(SYS) and not prev_q and len(r) > 15: keep.append((int(tn), r[:350]))
        prev_q = False
    uid = early_sess.set_index('session_id').user_id[sid]; out.setdefault(uid, []).extend([(sid, tn, r) for tn, r in keep])
res = {}
for u, v in out.items():
    idx = rng.permutation(len(v))[:30]; res[u] = [dict(session_id=v[i][0], turn=v[i][1], text=v[i][2]) for i in sorted(idx)]
json.dump(res, open('analysis_full/profile_feasibility/llm/profile_inputs.json', 'w'), indent=1)
print(len(users), 'users;', len(res), 'with prompts; prompts per user:', pd.Series({u: len(v) for u, v in res.items()}).describe()[['min','50%','max']].to_dict())

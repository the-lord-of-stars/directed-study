"""Add profile inputs for NEW users (prompt-level eligibility). Existing users' inputs are left untouched."""
import json, re, numpy as np, pandas as pd
P = 'analysis_full/profile_feasibility/llm/profile_inputs.json'; old = json.load(open(P))
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','created_at']).dropna(subset=['user_id'])
s['created_at'] = pd.to_datetime(s.created_at, utc=True); s = s.sort_values(['user_id','created_at'])
s['rank'] = s.groupby('user_id').cumcount() / s.groupby('user_id').user_id.transform('size'); s['half'] = np.where(s['rank'] < 0.5, 'early', 'late')
c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_number','turn_type','content'])
c = c[c.turn_type.isin(['user_prompt','assistant_response'])].drop_duplicates(['session_id','turn_number','turn_type']).sort_values(['session_id','turn_number'])
SYS = ('[Request interrupted','Base directory for this skill','<','Caveat:','This session is being continued')
half = s.set_index('session_id'); uid = half.user_id; hf = half.half
late_n = {}; early = {}
for sid, g in c[c.session_id.isin(s.session_id)].groupby('session_id'):
    u, h = uid[sid], hf[sid]; prev_q = False
    for tt, tx, tn in zip(g.turn_type, g.content.fillna(''), g.turn_number):
        if tt == 'assistant_response': prev_q = bool(re.search(r'\?\s*$', tx.strip())); continue
        r = tx.strip()
        if r and not r.startswith(SYS):
            if h == 'late': late_n[u] = late_n.get(u, 0) + 1
            elif not prev_q and len(r) > 15: early.setdefault(u, []).append((sid, int(tn), r[:350]))
        prev_q = False
rng = np.random.default_rng(1); new = {}
for u, v in early.items():
    if u in old or len(v) < 5 or late_n.get(u, 0) < 30: continue
    idx = rng.permutation(len(v))[:30]; new[u] = [dict(session_id=v[i][0], turn=v[i][1], text=v[i][2]) for i in sorted(idx)]
json.dump({**old, **new}, open(P, 'w'), indent=1); print('existing', len(old), 'new', len(new))

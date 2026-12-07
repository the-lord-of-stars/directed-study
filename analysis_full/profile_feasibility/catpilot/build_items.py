"""Assemble agent-question -> user-reply items (tool AskUserQuestion + text questions) for category/outcome labelling."""
import json, re, numpy as np, pandas as pd
D = 'analysis_full/profile_feasibility/catpilot/'
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','created_at']).dropna(subset=['user_id']); s['created_at'] = pd.to_datetime(s.created_at, utc=True)
a = pd.read_csv('analysis_full/profile_feasibility/asks.csv'); a = a[a.outcome.isin(['answered','declined'])].drop(columns=['user_id','repo_id','created_at']).merge(s, on='session_id')
c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_type','tool_call_id','content','tool_input_json','tool_name'])
res = c[c.turn_type == 'tool_result'].drop_duplicates(['session_id','tool_call_id'])[['session_id','tool_call_id','content']].rename(columns={'content':'res'})
use = c[c.tool_name.fillna('').str.endswith('AskUserQuestion')].drop_duplicates(['session_id','tool_call_id'])[['session_id','tool_call_id','tool_input_json']]
a = a.merge(res, on=['session_id','tool_call_id']).merge(use, on=['session_id','tool_call_id'])
def tq(j):
    try: return ' / '.join(q['question'] for q in json.loads(j)['questions'])
    except Exception: return ''
a['q'] = a.tool_input_json.map(tq).str[:400]
a['r'] = [ (r.split('User has answered your questions:',1)[-1].strip() if o == 'answered' else '[user declined the question tool]')[:400] for r, o in zip(a.res.fillna(''), a.outcome)]
a = a[a.q != ''][['user_id','session_id','created_at','turn_number','q','r']].assign(kind='option')
t = pd.read_csv('analysis_full/profile_feasibility/text_asks.csv').drop(columns=['user_id','repo_id','created_at']).merge(s, on='session_id').dropna(subset=['user_id'])
t = pd.DataFrame(dict(user_id=t.user_id, session_id=t.session_id, created_at=t.created_at, turn_number=t.turn_number, q=t.question.str[-400:], r=t.reply.fillna('').str[:400], kind='text'))
ev = pd.concat([a, t]).sort_values(['user_id','created_at','session_id','turn_number']).reset_index(drop=True)
n = ev.groupby('user_id').size(); elig = n[n >= 25].index; print('items', len(ev), 'users', ev.user_id.nunique(), '| users with >=25 items:', len(elig))
import os
EXT = os.environ.get('EXTEND') == '1'; old = pd.read_csv(D + 'items.csv') if EXT else None
rng = np.random.default_rng(11)
pick = sorted(set(elig) - set(old.user_id)) if EXT else rng.choice(sorted(elig), min(24, len(elig)), replace=False); rows = []
for u in pick:
    g = ev[ev.user_id == u].reset_index(drop=True); idx = np.unique(np.linspace(0, len(g) - 1, 25).round().astype(int)); rows.append(g.iloc[idx].assign(user_rank=np.arange(len(idx)), n_user_items=len(g)))
it = pd.concat(rows).reset_index(drop=True); off = len(old) if EXT else 0; it['item_id'] = ['i%03d' % (i + off) for i in range(len(it))]
if EXT: it = pd.concat([old, it]).reset_index(drop=True)
it.to_csv(D + 'items.csv', index=False); print('sampled', len(it), 'items from', it.user_id.nunique(), 'users; kinds', it.kind.value_counts().to_dict())

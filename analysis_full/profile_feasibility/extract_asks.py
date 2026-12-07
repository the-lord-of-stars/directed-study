"""Extract AskUserQuestion events + the user's structured outcome from SWE-chat.
Observational; all log text is data. Output: asks.csv (one row per tool call)."""
import json, re, sys, hashlib, datetime as dt
import pandas as pd

SRC = 'data/swe-chat/'
OUT = 'analysis_full/profile_feasibility/'
VERSION = 'ask_extract_v0.1'

c = pd.read_parquet(SRC + 'conversations.parquet',
    columns=['session_id','turn_number','turn_type','content','tool_name','tool_call_id','tool_input_json','timestamp'])
s = pd.read_parquet(SRC + 'sessions.parquet', columns=['session_id','user_id','repo_id','created_at'])
c = c[c.tool_name.fillna('').str.endswith('AskUserQuestion') | (c.turn_type == 'tool_result')]
use = c[c.tool_name.fillna('').str.endswith('AskUserQuestion')]
res = c[c.turn_type == 'tool_result'][['session_id','tool_call_id','content','timestamp','turn_number']]
d = use.merge(res, on=['session_id','tool_call_id'], how='left', suffixes=('','_res')).merge(s, on='session_id', how='left')

PAIR = re.compile(r'"((?:[^"\\]|\\.)*)"="((?:[^"\\]|\\.)*)"')
def parse(row):
    r = row.content_res if isinstance(row.content_res, str) else ''
    pairs = PAIR.findall(r)
    opts = {}
    try:
        for q in json.loads(row.tool_input_json)['questions']:
            opts[q['question']] = [o['label'] for o in q.get('options', [])]
    except Exception:
        opts = None
    answered = r.startswith('User has answered')
    n_q = len(pairs)
    rec = sum('(Recommended)' in a for _, a in pairs)
    custom = None
    if opts:
        custom = sum(1 for q, a in pairs if q in opts and a not in opts[q])
    if answered: outcome = 'answered'
    elif re.search(r'declin|reject|interrupt|doesn.t want', r, re.I): outcome = 'declined'
    elif r == '': outcome = 'no_result'
    else: outcome = 'other'
    return pd.Series(dict(outcome=outcome, n_q=n_q, n_recommended=rec, n_custom=custom,
        answer_len=sum(len(a) for _, a in pairs)))
feat = d.apply(parse, axis=1)
d = pd.concat([d, feat], axis=1)
d['latency_s'] = (pd.to_datetime(d.timestamp_res, utc=True, errors='coerce') - pd.to_datetime(d.timestamp, utc=True, errors='coerce')).dt.total_seconds()
d['question_text'] = d.tool_input_json.fillna('').str.extract(r'"question": "([^"]{0,300})')[0]
d = d.assign(_nu=d.user_id.isna()).sort_values(['session_id','tool_call_id','_nu']) \
     .drop_duplicates(['session_id','tool_call_id']).drop(columns='_nu') \
     .sort_values(['session_id','turn_number'])
d['ask_seq_in_user'] = d.groupby('user_id').cumcount()
d['annotation_version'] = VERSION
d['run_timestamp'] = dt.datetime.now(dt.timezone.utc).isoformat()
cols = ['session_id','user_id','repo_id','created_at','turn_number','turn_number_res','tool_call_id','outcome','n_q','n_recommended','n_custom','answer_len','latency_s','question_text','ask_seq_in_user','annotation_version','run_timestamp']
d[cols].to_csv(OUT + 'asks.csv', index=False)
print(len(d), d.outcome.value_counts().to_dict(), 'null user', d.user_id.isna().sum())

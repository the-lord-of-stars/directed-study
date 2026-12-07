"""Pilot: teacher-LLM profile updates from SWE-chat interaction windows. 24 random eligible users x 3 windows x 2 independent passes."""
import json, re, sys, datetime as dt, numpy as np, pandas as pd, concurrent.futures as cf
from pathlib import Path
sys.path.insert(0, 'analysis_full/scripts'); import claude_cli
D = Path('analysis_full/profile_feasibility/pilot'); INP = D / 'inputs.json'; OUT = D / 'annotations.jsonl'; FAIL = D / 'failures.jsonl'
PROMPT = (D / 'profile_update_prompt_v1.md').read_text(); MODEL = 'sonnet'; NW, WL = 3, 10
def build():
    s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','created_at']).dropna(subset=['user_id'])
    s['created_at'] = pd.to_datetime(s.created_at, utc=True)
    c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_number','turn_type','content'])
    c = c[c.turn_type.isin(['user_prompt','assistant_response'])].drop_duplicates(['session_id','turn_number','turn_type']).merge(s, on='session_id').sort_values(['user_id','created_at','session_id','turn_number'])
    SYS = ('[Request interrupted','Base directory for this skill','<','Caveat:','This session is being continued')
    users = {}
    for (u, sid), g in c.groupby(['user_id','session_id'], sort=False):
        prev = ''
        for tt, tx, tn in zip(g.turn_type, g.content.fillna(''), g.turn_number):
            if tt == 'assistant_response': prev = tx.strip()[-250:]; continue
            r = tx.strip()
            if len(r) > 5 and not r.startswith(SYS): users.setdefault(u, []).append(dict(session_id=sid, orig_turn=int(tn), agent=prev, user=r[:400])); prev = ''
    elig = sorted(u for u, v in users.items() if len(v) >= 30); rng = np.random.default_rng(7)
    pick = list(rng.choice(elig, 24, replace=False)); out = {}
    for u in pick:
        v = users[u]; n = len(v); starts = [int(0.1 * n), int(0.5 * n), max(0, int(0.9 * n) - WL)]
        wins = []
        for k, st in enumerate(starts):
            items = v[st:st + WL]; wins.append([dict(turn=f'W{k+1}T{i+1}', **it) for i, it in enumerate(items)])
        out[u] = dict(n_prompts=n, windows=wins)
    json.dump(dict(eligible_users=len(elig), users=out), open(INP, 'w'), indent=1); print('eligible', len(elig), 'sampled', len(out))
if not INP.exists(): build()
inp = json.load(open(INP))['users']
CONF = {"type":"string","enum":["High","Medium","Low","Insufficient evidence"]}
def fld(vals): return {"type":"object","properties":{"value":{"type":"string","enum":vals},"confidence":CONF,"evidence_turns":{"type":"array","items":{"type":"string"}}},"required":["value","confidence","evidence_turns"]}
SCHEMA = {"type":"object","properties":{"windows":{"type":"array","items":{"type":"object","properties":{"window":{"type":"integer"},
 "turn_evidence":{"type":"array","items":{"type":"object","properties":{"turn":{"type":"string"},"field":{"type":"string","enum":["question_length","number_per_prompt","format","timing","willingness","knowledge"]},"value":{"type":"string"},"explicitness":{"type":"string","enum":["explicit","implied"]},"quote":{"type":"string"},"confidence":{"type":"string","enum":["High","Medium","Low"]}},"required":["turn","field","value","explicitness","quote","confidence"]}},
 "profile_after":{"type":"object","properties":{"question_length":fld(["short","detailed","no_requirement","unknown"]),"number_per_prompt":fld(["single","multiple","no_requirement","unknown"]),"format":fld(["multiple_choice","structured","free_text","no_requirement","unknown"]),"timing":fld(["beginning_only","try_first_then_ask","no_requirement","unknown"]),"willingness":fld(["reluctant","normal","open","unknown"]),
   "knowledge":{"type":"array","items":{"type":"object","properties":{"topic":{"type":"string"},"status":{"type":"string","enum":["can_answer","cannot_answer","unknown"]},"evidence_turns":{"type":"array","items":{"type":"string"}},"confidence":CONF},"required":["topic","status","evidence_turns","confidence"]}}},"required":["question_length","number_per_prompt","format","timing","willingness","knowledge"]}},"required":["window","turn_evidence","profile_after"]}}},"required":["windows"]}
done = set()
if OUT.exists():
    for l in OUT.read_text().splitlines(): j = json.loads(l); done.add((j['user_id'], j['pass_id']))
def render(u):
    parts = []
    for k, w in enumerate(inp[u]['windows']):
        parts.append(f'=== WINDOW {k+1} ===')
        for it in w: parts.append(f'[{it["turn"]}] AGENT(prev, truncated): {it["agent"]!r}\n       USER: {it["user"]!r}')
    return '\n'.join(parts)
def work(task):
    u, pid = task; prompt = f'{PROMPT}\n\n<interactions untrusted="true">\n{render(u)}\n</interactions>'; err = ''
    for _ in range(2):
        try:
            r = claude_cli.run_prompt(prompt, MODEL, json_schema=SCHEMA); j = json.loads(r.text)
            return dict(user_id=u, pass_id=pid, prompt_version='profile_update_prompt_v1', annotation_version='pilot_v0.1', model_name=r.model, run_timestamp=dt.datetime.now(dt.timezone.utc).isoformat(), result=j)
        except claude_cli.ClaudeUsageExhausted: raise
        except Exception as e: err = str(e)[:300]
    return dict(user_id=u, pass_id=pid, error=err)
tasks = [(u, p) for p in ('A','B') for u in inp if (u, p) not in done]; print('todo', len(tasks), flush=True)
with cf.ThreadPoolExecutor(4) as ex:
    for res in ex.map(work, tasks):
        with open(FAIL if 'error' in res else OUT, 'a') as f: f.write(json.dumps(res) + '\n')
        print(res['user_id'], res['pass_id'], 'ERR' if 'error' in res else 'ok', flush=True)

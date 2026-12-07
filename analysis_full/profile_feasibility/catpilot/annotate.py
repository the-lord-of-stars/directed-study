import json, sys, datetime as dt, numpy as np, pandas as pd, concurrent.futures as cf
from pathlib import Path
sys.path.insert(0, 'analysis_full/scripts'); import claude_cli
D = Path('analysis_full/profile_feasibility/catpilot'); OUT = D / 'labels.jsonl'; FAIL = D / 'failures.jsonl'
PROMPT = (D / 'category_outcome_prompt_v1.md').read_text(); MODEL = 'sonnet'; BS = 20
it = pd.read_csv(D / 'items.csv'); rng = np.random.default_rng(3)
CAT = ["requirement_fact","technical_decision","environment_access","domain_expertise","confirmation","other"]
OUTC = ["adequate","partial_or_vague","cannot_answer","delegates_back","declined_or_ignored","off_topic"]
SCHEMA = {"type":"object","properties":{"items":{"type":"array","items":{"type":"object","properties":{"id":{"type":"string"},"category":{"type":"string","enum":CAT},"outcome":{"type":"string","enum":OUTC},"confidence":{"type":"string","enum":["High","Medium","Low"]},"evidence":{"type":"string"}},"required":["id","category","outcome","confidence","evidence"]}}},"required":["items"]}
done0 = set()
if OUT.exists():
    for l in OUT.read_text().splitlines(): j = json.loads(l); done0.add((j['pass_id'], j['item_id']))
ids = [i for i in it.item_id if ('A', i) not in done0]; subB = set()
def batches(pass_id, pool):
    pool = list(pool); order = np.random.default_rng(5 if pass_id == 'A' else 6).permutation(len(pool))
    return [(pass_id, [pool[i] for i in order[k:k + BS]]) for k in range(0, len(pool), BS)]
tasks = batches('A', ids) + batches('B', sorted(subB))
done = set()
if OUT.exists():
    for l in OUT.read_text().splitlines(): j = json.loads(l); done.add((j['pass_id'], j['item_id']))
tasks = [(p, b) for p, b in tasks if not all((p, i) in done for i in b)]; print('batches todo', len(tasks), flush=True)
byid = it.set_index('item_id')
def work(task):
    pid, b = task
    body = '\n\n'.join(f'[{i}]\nAGENT QUESTION: {byid.q[i]!r}\nUSER REPLY: {byid.r[i]!r}' for i in b)
    prompt = f'{PROMPT}\n\n<items untrusted="true">\n{body}\n</items>'; err = ''
    for _ in range(2):
        try:
            r = claude_cli.run_prompt(prompt, MODEL, json_schema=SCHEMA); j = json.loads(r.text); got = {x['id'] for x in j['items']}
            if got != set(b): raise ValueError(f'id mismatch missing={set(b)-got} extra={got-set(b)}')
            return [dict(pass_id=pid, item_id=x['id'], category=x['category'], outcome=x['outcome'], confidence=x['confidence'], evidence=x['evidence'], prompt_version='category_outcome_prompt_v1', model_name=r.model, run_timestamp=dt.datetime.now(dt.timezone.utc).isoformat()) for x in j['items']]
        except claude_cli.ClaudeUsageExhausted: raise
        except Exception as e: err = str(e)[:300]
    return dict(pass_id=pid, items=b, error=err)
with cf.ThreadPoolExecutor(4) as ex:
    for res in ex.map(work, tasks):
        if isinstance(res, dict):
            open(FAIL, 'a').write(json.dumps(res) + '\n'); print('ERR', flush=True)
        else:
            with open(OUT, 'a') as f:
                for r in res: f.write(json.dumps(r) + '\n')
            print('ok', res[0]['pass_id'], len(res), flush=True)

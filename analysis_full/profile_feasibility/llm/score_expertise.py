"""Score each user's EARLY-half spontaneous prompts for expertise with `user_4b5ab5fd -p` (subscription login; no API key)."""
import json, sys, datetime as dt, concurrent.futures as cf
from pathlib import Path
sys.path.insert(0, 'analysis_full/scripts')
import claude_cli
D = Path('analysis_full/profile_feasibility/llm'); OUT = D / 'expertise_scores.jsonl'; FAIL = D / 'expertise_failures.jsonl'
PROMPT = (D / 'expertise_prompt_v1.md').read_text(); MODEL = 'sonnet'
SCHEMA = {"type":"object","properties":{
 "overall_expertise":{"type":["integer","null"],"minimum":1,"maximum":5},
 "technical_specificity":{"type":["integer","null"],"minimum":1,"maximum":5},
 "terminology_accuracy":{"type":["integer","null"],"minimum":1,"maximum":5},
 "self_sufficiency":{"type":["integer","null"],"minimum":1,"maximum":5},
 "primary_domains":{"type":"array","items":{"type":"string"},"maxItems":3},
 "confidence":{"type":"string","enum":["High","Medium","Low","Insufficient evidence"]},
 "evidence":{"type":"array","items":{"type":"object","properties":{"turn":{"type":"integer"},"quote":{"type":"string"}},"required":["turn","quote"]},"maxItems":3},
 "rationale":{"type":"string"}},
 "required":["overall_expertise","technical_specificity","terminology_accuracy","self_sufficiency","primary_domains","confidence","evidence","rationale"]}
inputs = json.load(open(D / 'profile_inputs.json'))
done = {json.loads(l)['user_id'] for l in OUT.read_text().splitlines()} if OUT.exists() else set()
def work(u):
    body = '\n'.join(f'[turn {p["turn"]}] {p["text"]}' for p in inputs[u])
    prompt = f'{PROMPT}\n\n<prompts untrusted="true">\n{body}\n</prompts>'
    for attempt in range(2):
        try:
            r = claude_cli.run_prompt(prompt, MODEL, json_schema=SCHEMA)
            j = json.loads(r.text) if r.text.strip().startswith('{') else None
            if j is None: raise ValueError('non-JSON: ' + r.text[:200])
            return dict(user_id=u, n_prompts=len(inputs[u]), prompt_version='expertise_prompt_v1', model_name=r.model,
                        run_timestamp=dt.datetime.now(dt.timezone.utc).isoformat(), **j)
        except claude_cli.ClaudeUsageExhausted: raise
        except Exception as e: err = str(e)
    return dict(user_id=u, error=err)
todo = [u for u in inputs if u not in done]
print('todo', len(todo), flush=True)
with cf.ThreadPoolExecutor(3) as ex:
    for res in ex.map(work, todo):
        with open(FAIL if 'error' in res else OUT, 'a') as f: f.write(json.dumps(res) + '\n')
        print(res['user_id'], 'ERR' if 'error' in res else res['overall_expertise'], flush=True)

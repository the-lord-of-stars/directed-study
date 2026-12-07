"""Evaluate the profile-update pilot: evidence verification, coverage, two-pass agreement, human review package."""
import json, re, numpy as np, pandas as pd
from collections import Counter
D = 'analysis_full/profile_feasibility/pilot/'
inp = json.load(open(D + 'inputs.json'))['users']
ann = [json.loads(l) for l in open(D + 'annotations.jsonl')]
fails = [json.loads(l) for l in open(D + 'failures.jsonl')] if __import__('os').path.exists(D + 'failures.jsonl') else []
norm = lambda x: re.sub(r'\W+', ' ', x.lower()).strip()
turn_text = {u: {it['turn']: (it['user'], it['agent']) for w in v['windows'] for it in w} for u, v in inp.items()}
FIELDS = ['question_length','number_per_prompt','format','timing','willingness']
print(f'users sampled {len(inp)} (of {json.load(open(D+"inputs.json"))["eligible_users"]} eligible, >=30 human prompts) | annotations ok {len(ann)} | failures {len(fails)}')
ev = []; prof = {}
for a in ann:
    u, p = a['user_id'], a['pass_id']
    for w in a['result']['windows']:
        for e in w['turn_evidence']:
            tt = turn_text[u].get(e['turn']); user_t, agent_t = tt if tt else ('', '')
            q = norm(e['quote']); ok_user = bool(q) and q in norm(user_t); ok_any = ok_user or (bool(q) and q in norm(agent_t))
            ev.append(dict(user_id=u, pass_id=p, window=w['window'], quote_in_user_turn=ok_user, quote_in_any=ok_any, turn_exists=tt is not None, **e))
        prof[(u, p, w['window'])] = w['profile_after']
ev = pd.DataFrame(ev)
print('\n== Evidence items:', len(ev), '| turn id exists %.3f | quote verbatim in USER turn %.3f | in user or agent text %.3f' % (ev.turn_exists.mean(), ev.quote_in_user_turn.mean(), ev.quote_in_any.mean()))
print(ev.groupby('field').agg(items=('turn','size'), explicit=('explicitness', lambda s: (s == 'explicit').mean()), verified=('quote_in_any','mean')).round(2))
print('confidence of evidence items:', ev.confidence.value_counts().to_dict())
users = list(inp); cov = {}
print('\n== Coverage (denominator: sampled users; evidence in any of 3 windows; pass A | pass B)')
for f in FIELDS + ['knowledge']:
    r = []
    for p in 'AB':
        has = sum(1 for u in users if ((ev.user_id == u) & (ev.pass_id == p) & (ev.field == f)).any()); r.append(has)
    print(f'  {f:18s} users with >=1 evidence item: {r[0]}/{len(users)} | {r[1]}/{len(users)}')
print('\n== Final profile (after window 3): non-unknown values per field, and two-pass agreement')
def val(u, p, f):
    x = prof.get((u, p, 3));  return None if x is None else x[f]['value']
for f in FIELDS:
    pairs = [(val(u, 'A', f), val(u, 'B', f)) for u in users if val(u, 'A', f) is not None and val(u, 'B', f) is not None]
    nA = sum(a != 'unknown' for a, _ in pairs); nB = sum(b != 'unknown' for _, b in pairs)
    either = [(a, b) for a, b in pairs if a != 'unknown' or b != 'unknown']; both = [(a, b) for a, b in pairs if a != 'unknown' and b != 'unknown']
    cats = sorted({x for pr in pairs for x in pr}); n = len(pairs)
    po = np.mean([a == b for a, b in pairs]) if pairs else np.nan
    pe = sum((sum(a == c for a, _ in pairs) / n) * (sum(b == c for _, b in pairs) / n) for c in cats) if n else np.nan
    kappa = (po - pe) / (1 - pe) if n and pe < 1 else np.nan
    print(f'  {f:18s} non-unknown A={nA} B={nB} | both-known agree {np.mean([a==b for a,b in both]) if both else float("nan"):.2f} (n={len(both)}) | either-known agree {np.mean([a==b for a,b in either]) if either else float("nan"):.2f} (n={len(either)}) | kappa(all, incl unknown)={kappa:.2f}')
print('\n== Knowledge items (after window 3)')
def kitems(u, p, w=3): return [k for k in prof.get((u, p, w), {}).get('knowledge', []) if k['status'] != 'unknown']
for p in 'AB': 
    ks = [k for u in users for k in kitems(u, p)]; print(f'  pass {p}: items {len(ks)} | can_answer {sum(k["status"]=="can_answer" for k in ks)} | cannot_answer {sum(k["status"]=="cannot_answer" for k in ks)} | users with >=1 item {sum(bool(kitems(u,p)) for u in users)} | confidence {dict(Counter(k["confidence"] for k in ks))}')
bin_agree = [bool(kitems(u, 'A')) == bool(kitems(u, 'B')) for u in users]; print('  binary agreement (user has any known knowledge item):', round(np.mean(bin_agree), 2))
jac = []
for u in users:
    sa = {t for k in kitems(u, 'A') for t in k['evidence_turns']}; sb = {t for k in kitems(u, 'B') for t in k['evidence_turns']}
    if sa or sb: jac.append(len(sa & sb) / len(sa | sb))
print(f'  evidence-turn Jaccard between passes (users with any item): mean {np.mean(jac) if jac else float("nan"):.2f}, n={len(jac)}')
# review package: evidence items, prioritising knowledge and low-confidence, plus a random sample
rv = ev.copy(); rv['user_text'] = [turn_text[u].get(t, ('', ''))[0][:300] for u, t in zip(rv.user_id, rv.turn)]
rv['review_priority'] = np.where(rv.field == 'knowledge', 0, np.where(rv.confidence == 'Low', 1, 2))
rv = rv.sort_values(['review_priority','user_id']).groupby('review_priority').head(40)
rv[['user_id','pass_id','window','turn','field','value','explicitness','confidence','quote','quote_in_any','user_text']].assign(human_label='', human_comment='').to_csv(D + 'review_package.csv', index=False)
ev.to_csv(D + 'evidence_items.csv', index=False); print('\nwrote review_package.csv (%d rows), evidence_items.csv' % len(rv))

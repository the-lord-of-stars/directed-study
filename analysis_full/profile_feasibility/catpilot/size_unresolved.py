"""Size the 'agent asked something the user could not resolve' events across ALL text questions with a user reply (rule-based, multilingual)."""
import json, re, numpy as np, pandas as pd
D = 'analysis_full/profile_feasibility/catpilot/'
CANNOT = re.compile(r"(\bi don'?t know\b|\bdont know\b|\bnot sure\b|\bno idea\b|\bidk\b|\bunsure\b|\bi'?m not (sure|familiar|certain)\b|\bdon'?t (really )?(know|remember|understand)\b|\bno clue\b|分からない|わからない|知らない|不知道|不清楚|不确定|不太清楚|不太确定|不了解|不懂)", re.I)
DELEG = re.compile(r"(\byou decide\b|\bup to you\b|\byour call\b|\bwhatever you (think|prefer|like)\b|\byour choice\b|\byou choose\b|\byou pick\b|\buse your (best )?judg(e)?ment\b|\bdoesn'?t matter\b|\bdon'?t care\b|\bi trust you\b|任せ|あなたに|你决定|你来定|你来选|随你|看你|你看着办)", re.I)
INVEST = re.compile(r"(\bhave a look\b|\btake a look\b|\bcheck (it )?yourself\b|\bfigure (it|this|that) out\b|\blook (it|that|this) up\b|\bsee for yourself\b|\bsearch (for|the|it)\b|\bfind out\b|\binvestigate\b|\byou can check\b|\bcan you (check|look|find|search)\b|調べて|確認して|查一下|你查|你去查|看一下)", re.I)
ASKBACK = re.compile(r"(\bwhat (is|are|does|do)\b|\bwhy\b|\bhow (do|does|would|can)\b|\bwhat do you mean\b|\bcan you explain\b|\bwhat'?s\b|とは|って何|什么是|为什么|是什么意思)", re.I)
def flags(r):
    r = r or ''; short = len(r) < 200
    return dict(cannot=bool(CANNOT.search(r)), delegate=bool(DELEG.search(r)), investigate=bool(INVEST.search(r)) and short, askback=bool(ASKBACK.search(r)) and short and ('?' in r or '？' in r))
t = pd.read_csv('analysis_full/profile_feasibility/text_asks.csv'); F = pd.DataFrame([flags(r) for r in t.reply.fillna('')]); t = pd.concat([t, F], axis=1)
t['strict'] = t.cannot | t.delegate; t['broad'] = t.cannot | t.delegate | t.investigate | t.askback
print(f'text questions with a human reply: {len(t)} | with known user: {t.user_id.notna().sum()} | users: {t.user_id.nunique()}')
print('\n== Event counts (denominator = text questions with reply; share in parentheses)')
for k in ['cannot','delegate','investigate','askback','strict','broad']: print(f'  {k:12s} {int(t[k].sum()):5d} ({t[k].mean()*100:.1f}%) | known-user events {int(t[t.user_id.notna()][k].sum())}')
a = pd.read_csv('analysis_full/profile_feasibility/asks.csv'); print(f'\ntool AskUserQuestion: {len(a[a.outcome.isin(["answered","declined"])])} valid | declined {int((a.outcome=="declined").sum())} | with user: {int(((a.outcome=="declined")&a.user_id.notna()).sum())}')
g = t[t.user_id.notna()]
print('\n== Users with >=k strict events | broad events (users with a known-user reply)')
for k in (1, 2, 3, 5): print(f'  >={k}: strict {(g.groupby("user_id").strict.sum()>=k).sum()} | broad {(g.groupby("user_id").broad.sum()>=k).sum()}')
ev = g.groupby('user_id').agg(n=('strict','size'), strict=('strict','sum'), broad=('broad','sum')); ev['strict_rate'] = ev.strict/ev.n
print('top users by strict events:'); print(ev.sort_values('strict', ascending=False).head(6).round(3).to_string())
print('share of strict events from top-3 users: %.2f' % (ev.strict.sort_values(ascending=False).head(3).sum()/ev.strict.sum()))
# precision / recall of the regex against the LLM labels on the 1,050 sample (text items only)
it = pd.read_csv(D + 'items.csv'); L = pd.DataFrame([json.loads(l) for l in open(D + 'labels.jsonl')]); L = L[L.pass_id == 'A'].drop_duplicates('item_id').set_index('item_id')
d = it.set_index('item_id').join(L[['category','outcome']], how='inner'); d = d[d.kind == 'text'].copy()
FL = pd.DataFrame([flags(r) for r in d.r.fillna('')], index=d.index); d = pd.concat([d, FL], axis=1); d['strict'] = d.cannot | d.delegate; d['broad'] = d.strict | d.investigate | d.askback
d['llm_strict'] = d.outcome.isin(['cannot_answer','delegates_back']); d['llm_unres'] = d.outcome.isin(['cannot_answer','delegates_back','partial_or_vague'])
print(f'\n== Regex vs LLM labels on {len(d)} labelled text items')
for k, tgt in [('strict','llm_strict'), ('broad','llm_unres')]:
    tp = (d[k] & d[tgt]).sum(); print(f'  {k:6s} flagged {int(d[k].sum()):3d} | LLM-positive {int(d[tgt].sum()):3d} | precision {tp/max(d[k].sum(),1):.2f} | recall {tp/max(d[tgt].sum(),1):.2f}')
print('  LLM outcome among strict-flagged:', d[d.strict].outcome.value_counts().to_dict())
print('  LLM categories of LLM-strict events (cannot/delegate):', d[d.llm_strict].category.value_counts().to_dict())
print('  LLM outcome rate of non-adequate by category:'); print((d[d.category.isin(["requirement_fact","technical_decision","environment_access","domain_expertise"])].groupby('category').outcome.value_counts(normalize=True).unstack().fillna(0).round(2)[['adequate','partial_or_vague','cannot_answer','delegates_back','declined_or_ignored','off_topic']]).to_string())
t[t.strict][['user_id','question','reply','cannot','delegate']].to_csv(D + 'unresolved_strict_events.csv', index=False)

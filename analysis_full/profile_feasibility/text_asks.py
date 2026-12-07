"""Text-question -> next human reply coding (rule-based v0.1, needs LLM/human validation)."""
import re, numpy as np, pandas as pd
c = pd.read_parquet('data/swe-chat/conversations.parquet', columns=['session_id','turn_number','turn_type','content','timestamp'])
s = pd.read_parquet('data/swe-chat/sessions.parquet', columns=['session_id','user_id','repo_id','created_at'])
c = c[c.turn_type.isin(['assistant_response','user_prompt'])].drop_duplicates(['session_id','turn_number','turn_type']).sort_values(['session_id','turn_number'])
SYS = ('[Request interrupted','Base directory for this skill','<','Caveat:','This session is being continued')
UNSURE = re.compile(r"\b(i don'?t know|dont know|not sure|no idea|idk|unsure|i'?m not (sure|familiar|certain)|don'?t (really )?(know|remember|understand)|haven'?t (looked|checked)|no clue)\b", re.I)
DELEG = re.compile(r"\b(you decide|up to you|your call|whatever you (think|prefer|like)|your choice|you choose|you pick|use your (best )?judg(e)?ment|doesn'?t matter|don'?t care|either (is|way|one)|you figure|figure it out|do what you think|your (best )?(guess|recommendation))\b", re.I)
BACKQ = re.compile(r"(what do you mean|what does .* mean|why\b|can you explain|what is |what are |how (do|does|would))", re.I)
rows = []
for sid, g in c.groupby('session_id', sort=False):
    t = g.turn_type.values; txt = g.content.fillna('').values; tn = g.turn_number.values
    for i in range(len(g)):
        if t[i] != 'assistant_response' or not re.search(r'\?\s*$', txt[i].strip()): continue
        for j in range(i+1, len(g)):
            if t[j] == 'assistant_response': break
            if t[j] == 'user_prompt':
                r = txt[j].strip()
                if r.startswith(SYS) or not r: break
                rows.append((sid, tn[i], txt[i][-300:], r[:600], len(r))); break
d = pd.DataFrame(rows, columns=['session_id','turn_number','question','reply','reply_len']).merge(s, on='session_id', how='left')
d['unsure'] = d.reply.str.contains(UNSURE); d['deleg'] = d.reply.str.contains(DELEG)
d['backq'] = d.reply.str.contains(BACKQ) & (d.reply_len < 200)
d['code'] = np.select([d.unsure, d.deleg, d.backq], ['unsure','delegate','counter_question'], 'substantive_or_other')
d.to_csv('analysis_full/profile_feasibility/text_asks.csv', index=False)
print(len(d), 'with user', d.user_id.notna().sum(), 'users', d.user_id.nunique()); print(d.code.value_counts(normalize=True).round(3))
pd.set_option('display.max_colwidth', 200); pd.set_option('display.width', 250)
for k in ['unsure','delegate','counter_question']:
    print('==', k); print(d[d.code == k].sample(8, random_state=1)[['question','reply']].to_string())

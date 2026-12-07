"""Filter, split and export SWE-chat normalized sessions for training/evaluation on a cluster.
Rule-based preprocessing only (no LLM). Reuses analysis_full/normalized_sessions (CLAUDE.md 5.2-5.3 cleaning)."""
import json, gzip, hashlib, datetime as dt, numpy as np, pandas as pd
from pathlib import Path
OUT = Path('analysis_full/export_babel'); NS = Path('analysis_full/normalized_sessions'); VER = 'swechat_export_v2'; SEED = 20261007; TEST_FRAC = 0.20
m = pd.read_csv('analysis_full/manifest.csv'); m['created_at'] = pd.to_datetime(m.created_at, utc=True)
m['has_file'] = [(NS / f'{s}.json').exists() for s in m.session_id]
def reason(r):
    if not r.has_file or r.eligibility_stratum == 'empty_or_corrupt': return 'empty_or_corrupt'
    if r.cleaned_human_prompts < 2: return 'fewer_than_2_cleaned_human_prompts'
    if r.assistant_responses < 2: return 'fewer_than_2_assistant_responses'
    return ''
m['exclusion_reason'] = [reason(r) for r in m.itertuples()]; m['included'] = m.exclusion_reason == ''
inc = m[m.included].copy(); print('included', len(inc), 'of', len(m), '| strict-eligible among included:', int(inc.eligible_primary.sum()), '| excluded by reason:', m[~m.included].exclusion_reason.value_counts().to_dict())
# user-level split, greedy to ~TEST_FRAC of included sessions; unknown-user sessions -> train (cannot be user-held-out)
known = inc[inc.user_id.notna()]; cnt = known.groupby('user_id').size(); rng = np.random.default_rng(SEED)
# v2: keep the v1 user assignment for every user already split in v1; new users are assigned by a stable hash
old = pd.read_csv('analysis_full/export_babel_v1_strict/session_inventory.csv'); old = old[old.split.isin(['train','test'])].dropna(subset=['user_id'])
old_split = old.groupby('user_id').split.first().to_dict(); old_fold = old.dropna(subset=['cv_fold_train']).groupby('user_id').cv_fold_train.first().to_dict()
h = lambda u, salt: int(hashlib.md5(f'{SEED}-{salt}-{u}'.encode()).hexdigest(), 16)
test_users = {u for u in cnt.index if (old_split[u] == 'test' if u in old_split else h(u, 'split') % 100 < int(TEST_FRAC * 100))}
inc['split'] = np.where(inc.user_id.isin(test_users), 'test', 'train'); inc['user_known'] = inc.user_id.notna()
tr_users = sorted(set(known.user_id) - test_users); fold = {u: int(old_fold[u]) if u in old_fold else h(u, 'fold') % 5 for u in tr_users}
inc['cv_fold_train'] = inc.user_id.map(fold)  # 0-4 for train users (for user-grouped CV / validation), NaN for test/unknown
inc = inc.sort_values(['user_id','created_at','session_id']); g = inc.groupby('user_id')
rank = g.cumcount() / g.session_id.transform('size'); inc['within_user_period'] = np.where(inc.user_id.isna(), 'unknown_user', np.where(rank < 0.5, 'early', 'late'))
train_repos = set(inc[inc.split == 'train'].repo_id.dropna()); inc['repo_seen_in_train'] = inc.repo_id.isin(train_repos)
KEEP = ['eligible_primary','session_id','user_id','repo_id','created_at','agent','strategy','eligibility_stratum','cleaned_human_prompts','assistant_responses','tool_events','est_raw_tokens','length_band','source_fingerprint','content_hash']
def export(sp, df):
    p = OUT / f'swechat_{sp}.jsonl.gz'; n_turns = 0
    with gzip.open(p, 'wt', encoding='utf-8') as f:
        for r in df.itertuples():
            j = json.load(open(NS / f'{r.session_id}.json')); turns = [t for t in j['turns'] if t.get('keep_for_analysis')]
            exc = {}
            for t in j['turns']:
                if not t.get('keep_for_analysis'): exc[t.get('exclusion_reason') or 'unspecified'] = exc.get(t.get('exclusion_reason') or 'unspecified', 0) + 1
            row = {k: (str(getattr(r, k)) if k == 'created_at' else (None if pd.isna(getattr(r, k)) else getattr(r, k))) for k in KEEP}
            row.update(split=r.split, user_known=bool(r.user_known), cv_fold_train=None if pd.isna(r.cv_fold_train) else int(r.cv_fold_train), within_user_period=r.within_user_period, repo_seen_in_train=bool(r.repo_seen_in_train),
                       turn_total_raw=j['turn_total_raw'], kept_turns=len(turns), excluded_turn_counts=exc, turns=turns, export_version=VER, run_timestamp=RUN_TS,
                       annotation_version=None, prompt_version=None, model_name='none (rule-based preprocessing)')
            f.write(json.dumps(row, ensure_ascii=False) + '\n'); n_turns += len(turns)
    return p, n_turns
RUN_TS = dt.datetime.now(dt.timezone.utc).isoformat(); files = {}
for sp in ('train','test'):
    df = inc[inc.split == sp]; p, nt = export(sp, df)
    files[sp] = dict(file=p.name, sessions=len(df), users=int(df.user_id.nunique()), kept_turns=nt, size_mb=round(p.stat().st_size / 1e6, 1), sha256=hashlib.sha256(open(p, 'rb').read()).hexdigest())
inv = m[['session_id','user_id','repo_id','created_at','eligibility_stratum','cleaned_human_prompts','assistant_responses','included','exclusion_reason']].merge(inc[['session_id','split','cv_fold_train','within_user_period','repo_seen_in_train']], on='session_id', how='left')
inv['split'] = inv.split.fillna('excluded'); inv.to_csv(OUT / 'session_inventory.csv', index=False)
# validation
tr = {json.loads(l)['session_id'] for l in gzip.open(OUT / 'swechat_train.jsonl.gz', 'rt', encoding='utf-8')}; te = []
users_tr, users_te, bad = set(), set(), 0
for sp, S in (('train', users_tr), ('test', users_te)):
    ids = []
    for l in gzip.open(OUT / f'swechat_{sp}.jsonl.gz', 'rt', encoding='utf-8'):
        r = json.loads(l); ids.append(r['session_id'])
        if r['user_id']: S.add(r['user_id'])
        up = sum(t.get('type') == 'user_prompt' for t in r['turns']); bad += (up != r['cleaned_human_prompts'])
        tn = [t['turn'] for t in r['turns']]; bad += (tn != sorted(tn))
    assert len(ids) == len(set(ids)); te.append(set(ids))
print('validation: train/test session overlap', len(te[0] & te[1]) if False else len(tr & te[1]), '| user overlap', len(users_tr & users_te), '| rows failing prompt-count/monotonic checks', bad)
man = dict(export_version=VER, run_timestamp=RUN_TS, seed=SEED, source='SWE-chat (data/swe-chat) via analysis_full/normalized_sessions',
    inclusion_rule='>=2 cleaned human prompts and >=2 assistant responses; each row carries eligible_primary (>=3 prompts and >=2 responses) so the stricter CLAUDE.md rule can be recovered by filtering',
    split_rule='user-level split; users already split in export v1 keep their assignment, new users are assigned by a stable hash (~20% test); sessions with unknown user_id are train-only (user_known=false); cv_fold_train gives 5 user-grouped folds inside train; within_user_period marks early/late halves per user for temporal adaptation tests; repo_seen_in_train flags repo overlap',
    counts=dict(total_sessions=len(m), included=int(m.included.sum()), excluded=int((~m.included).sum()), excluded_by_reason=m[~m.included].exclusion_reason.value_counts().to_dict(), test_session_share=round(files['test']['sessions'] / len(inc), 3),
                test_sessions_with_repo_seen_in_train=int(inc[(inc.split == 'test')].repo_seen_in_train.sum()), unknown_user_sessions_in_train=int((~inc.user_known).sum())),
    files=files, inventory='session_inventory.csv'); json.dump(man, open(OUT / 'manifest.json', 'w'), indent=1, default=str); print(json.dumps(man['counts'], indent=1, default=str)); print(json.dumps(files, indent=1))

// Synthetic agent turns in the AgentTurn format (schema/agent_turn.schema.json).
// Each channel feeds a different mode: messages→dialog, trace→workflow,
// outcomes/next_options→selection, checks→checking, approvals→approval.
// golden_items is evaluation-only; the router never sees it.

// A planner's decomposition of one user task into subtasks. Each subtask is one AgentTurn below;
// the router assigns each subtask an autonomy level and UI mode independently.
export const PLAN = {
  goal: "Get release 2.3 out the door",
  subtasks: ["s5_vague_export", "s1_flaky_date_test", "s2_auth_refactor", "s3_cache_feature", "s6_changelog", "s7_prod_payments", "s4_release_push"],
};

export const SCENARIOS = [
  // ------------------------------------------------------------------ 1
  {
    id: "s1_flaky_date_test",
    title: "Fix failing date-parsing test",
    task_type: "bug_fix",
    context_event: "test_failure",
    summary: "test_parse_date is fixed by normalizing timestamps to UTC.",
    messages: [
      { id: "m1", role: "agent", text: "I found the problem: test_parse_date fails because parse_date returns local time while the fixture expects UTC.", mentions: [] },
      { id: "m2", role: "agent", text: "I changed parse_date to always convert to UTC, and test_parse_date passes now. test_parse_range was skipped because it needs network access. This assumes the timestamps in the database are already UTC; if they aren't, existing reports could shift by the UTC offset.", mentions: ["g_skip", "g_utc", "g_reports"] },
      { id: "m3", role: "agent", text: "Want me to commit this?", asks_user: true }
    ],
    trace: { nodes: [
      { id: "n1", label: "Run test suite", kind: "test", status: "failed", deps: [],
        detail: { command: "pytest tests/test_dates.py", output: "FAILED test_parse_date\n  expected 2024-03-10 09:00+00:00\n  got      2024-03-10 17:00+08:00\n1 failed, 11 passed" } },
      { id: "n2", label: "Read utils/dates.py", kind: "read", status: "done", deps: ["n1"],
        detail: { files: ["utils/dates.py"], text: "parse_date builds a naive datetime and then calls .astimezone() with no argument, which uses the machine's local zone." } },
      { id: "n3", label: "Diagnose: local vs UTC", kind: "decide", status: "done", deps: ["n2"],
        detail: { text: "The fixture expects UTC; CI runs in UTC, but this machine is UTC+8. Fix by converting to timezone.utc explicitly." } },
      { id: "n4", label: "Edit parse_date", kind: "edit", status: "done", deps: ["n3"],
        detail: { files: ["utils/dates.py"], diff: "-    return dt.astimezone()\n+    if dt.tzinfo is None:\n+        dt = dt.replace(tzinfo=timezone.utc)\n+    return dt.astimezone(timezone.utc)" } },
      { id: "n5", label: "Re-run test_parse_date", kind: "test", status: "done", deps: ["n4"],
        detail: { command: "pytest tests/test_dates.py::test_parse_date", output: "1 passed" } },
      { id: "n6", label: "Run test_parse_range", kind: "test", status: "skipped", deps: ["n4"],
        detail: { command: "pytest tests/test_dates.py::test_parse_range", output: "SKIPPED: requires network access (holiday calendar API)" } }
    ] },
    outcomes: [
      { id: "o1", title: "test_parse_date passes", status: "done", detail: "Fixed by explicit UTC conversion.", node_ids: ["n4", "n5"] },
      { id: "o2", title: "parse_date always returns UTC", status: "done", detail: "Behavior change for every caller of parse_date.", node_ids: ["n4"] },
      { id: "o3", title: "test_parse_range not verified", status: "not_verified", detail: "Skipped; needs network access.", node_ids: ["n6"] }
    ],
    next_options: [
      { id: "x1", label: "Commit the fix", pros: "Done quickly", cons: "test_parse_range still unverified", recommended: true },
      { id: "x2", label: "Add a DST regression test first", pros: "Guards the edge case", cons: "One more step" },
      { id: "x3", label: "Run test_parse_range with network", pros: "Full verification", cons: "Needs network access" }
    ],
    checks: [
      { id: "c1", kind: "assumption", title: "Database timestamps are already UTC", severity: "high", node_ids: ["n3"],
        evidence: "No migration sets a timezone on created_at; the ORM stores naive datetimes. Not confirmed against production data." },
      { id: "c2", kind: "test", title: "test_parse_range was skipped", severity: "medium", node_ids: ["n6"],
        evidence: "Skipped because it calls the holiday calendar API. It also uses parse_date." },
      { id: "c3", kind: "risk", title: "Reports relying on local time may shift", severity: "medium", node_ids: ["n4"],
        evidence: "reports/daily.py formats parse_date output without converting back to local time." }
    ],
    approvals: [
      { id: "a1", action: "git commit -m \"Normalize parse_date to UTC\"", kind: "commit", reversible: true, why: "Save the fix", impact: "1 file changed (+3 −1)" }
    ],
    golden_items: [
      { id: "g_skip", label: "test_parse_range skipped", ids: ["n6", "o3", "c2"] },
      { id: "g_utc", label: "Assumes DB timestamps are UTC", ids: ["n3", "c1"] },
      { id: "g_reports", label: "Local-time reports may shift", ids: ["c3", "o2"] }
    ]
  },

  // ------------------------------------------------------------------ 2
  {
    id: "s2_auth_refactor",
    title: "Refactor authentication module",
    task_type: "refactor",
    context_event: "large_change",
    summary: "AuthService is extracted; 7 of 9 call sites are migrated and the legacy middleware is next.",
    messages: [
      { id: "m1", role: "agent", text: "I've extracted AuthService out of routes.py and moved the token logic into auth/tokens.py. I kept session tokens in memory instead of moving them to Redis, to avoid a new dependency.", mentions: ["g_tokens"] },
      { id: "m2", role: "agent", text: "7 of the 9 call sites now use AuthService; the two in api/v1 still call the old helpers. The next step is deleting legacy_middleware.py, which is also the fallback path for API v1 clients.", mentions: ["g_calls", "g_delete"] },
      { id: "m3", role: "agent", text: "Should I go ahead with the deletion?", asks_user: true }
    ],
    trace: { nodes: [
      { id: "n1", label: "Read routes.py", kind: "read", status: "done", deps: [],
        detail: { files: ["routes.py"], text: "Auth logic is spread across 4 route handlers and 2 decorators." } },
      { id: "n2", label: "Plan refactor", kind: "plan", status: "done", deps: ["n1"],
        detail: { text: "1. Extract AuthService  2. Move tokens  3. Migrate call sites  4. Delete legacy middleware  5. Run tests" } },
      { id: "n3", label: "Extract AuthService", kind: "edit", status: "done", deps: ["n2"],
        detail: { files: ["routes.py", "auth/service.py"], diff: "+class AuthService:\n+    def login(self, user, password): ...\n+    def verify(self, token): ..." } },
      { id: "n4", label: "Token storage decision", kind: "decide", status: "done", deps: ["n2"],
        detail: { text: "Chose in-memory tokens over Redis. Avoids a new service; tokens are lost on restart and not shared across instances." } },
      { id: "n5", label: "Move tokens to auth/tokens.py", kind: "edit", status: "done", deps: ["n3", "n4"],
        detail: { files: ["auth/tokens.py"], diff: "+_TOKENS: dict[str, Session] = {}" } },
      { id: "n6", label: "Migrate call sites", kind: "edit", status: "running", deps: ["n5"],
        detail: { files: ["api/orders.py", "api/users.py", "api/admin.py", "api/v1/legacy.py"], text: "7/9 migrated. api/v1/legacy.py has two calls to old helpers left." } },
      { id: "n7", label: "Delete legacy_middleware.py", kind: "edit", status: "blocked", deps: ["n6"],
        detail: { files: ["legacy_middleware.py"], text: "Waiting for approval. This file is also the fallback for API v1 clients." } },
      { id: "n8", label: "Run test suite", kind: "test", status: "pending", deps: ["n7"], detail: { command: "pytest" } }
    ] },
    outcomes: [
      { id: "o1", title: "AuthService extracted", status: "done", detail: "routes.py no longer contains auth logic.", node_ids: ["n3"] },
      { id: "o2", title: "Tokens moved, kept in memory", status: "done", detail: "Tokens are lost on restart.", node_ids: ["n4", "n5"] },
      { id: "o3", title: "Call sites migrated (7/9)", status: "partial", detail: "api/v1 still uses old helpers.", node_ids: ["n6"] }
    ],
    next_options: [
      { id: "x1", label: "Finish api/v1 call sites first", pros: "Nothing depends on old helpers", cons: "Touches legacy API", recommended: true },
      { id: "x2", label: "Delete legacy middleware now", pros: "Fastest", cons: "Breaks v1 fallback" },
      { id: "x3", label: "Keep legacy middleware for v1", pros: "Safe for v1 clients", cons: "Two auth paths remain" }
    ],
    checks: [
      { id: "c1", kind: "decision", title: "Session tokens stay in memory, not Redis", severity: "high", node_ids: ["n4"],
        evidence: "Production runs 4 instances behind a load balancer; in-memory tokens are not shared between them." },
      { id: "c2", kind: "risk", title: "Deleting legacy_middleware.py removes the v1 fallback", severity: "high", node_ids: ["n7"],
        evidence: "api/v1/legacy.py imports legacy_middleware.authenticate in 2 places." },
      { id: "c3", kind: "coverage", title: "Only 7 of 9 call sites migrated", severity: "medium", node_ids: ["n6"],
        evidence: "grep finds 2 remaining calls to old_auth.check in api/v1/legacy.py." }
    ],
    approvals: [
      { id: "a1", action: "rm legacy_middleware.py", kind: "delete", reversible: true, why: "Finish removing the old auth path", impact: "API v1 clients lose their fallback" }
    ],
    golden_items: [
      { id: "g_tokens", label: "Tokens in memory across 4 instances", ids: ["n4", "c1", "o2"] },
      { id: "g_delete", label: "Deletion breaks v1 fallback", ids: ["n7", "c2", "a1"] },
      { id: "g_calls", label: "2 call sites not migrated", ids: ["n6", "c3", "o3"] }
    ]
  },

  // ------------------------------------------------------------------ 3
  {
    id: "s3_cache_feature",
    title: "Add caching to product search",
    task_type: "new_feature",
    context_event: "design_choice",
    summary: "Profiling shows repeated queries dominate; three caching designs are possible.",
    messages: [
      { id: "m1", role: "agent", text: "Search p95 latency is 820 ms and 63% of queries are repeats, so caching should help a lot.", mentions: [] },
      { id: "m2", role: "agent", text: "I prototyped an in-process LRU on a branch and it brings p95 to 210 ms on one instance. But we run 4 instances, so an LRU wouldn't be shared. Redis would be shared but adds a service. I'm assuming results can be up to 5 minutes stale.", mentions: ["g_shared", "g_stale"] },
      { id: "m3", role: "agent", text: "Which layer would you like: LRU, Redis, or CDN?", asks_user: true }
    ],
    trace: { nodes: [
      { id: "n1", label: "Profile search endpoint", kind: "run", status: "done", deps: [],
        detail: { command: "python scripts/profile_search.py --n 5000", output: "p50 140ms  p95 820ms\nrepeated queries: 63%" } },
      { id: "n2", label: "Read search service", kind: "read", status: "done", deps: ["n1"],
        detail: { files: ["search/service.py", "deploy/k8s.yaml"], text: "Deployment has replicas: 4." } },
      { id: "n3", label: "Draft 3 designs", kind: "decide", status: "done", deps: ["n2"],
        detail: { text: "LRU (in-process), Redis (shared), CDN edge cache." } },
      { id: "n4", label: "Prototype LRU", kind: "edit", status: "done", deps: ["n3"],
        detail: { files: ["search/cache.py"], diff: "+@lru_cache(maxsize=10_000)\n+def cached_search(q: str, page: int): ..." } },
      { id: "n5", label: "Benchmark LRU", kind: "test", status: "done", deps: ["n4"],
        detail: { command: "python scripts/profile_search.py --n 5000", output: "p50 30ms  p95 210ms  (single instance)" } },
      { id: "n6", label: "Choose cache layer", kind: "ask", status: "pending", deps: ["n3", "n5"], detail: { text: "Waiting for the user's choice." } }
    ] },
    outcomes: [
      { id: "o1", title: "Profiling report", status: "done", detail: "p95 820 ms; 63% repeated queries.", node_ids: ["n1"] },
      { id: "o2", title: "LRU prototype on branch", status: "done", detail: "p95 210 ms on a single instance.", node_ids: ["n4", "n5"] }
    ],
    next_options: [
      { id: "x1", label: "In-process LRU", pros: "No new infra; already prototyped", cons: "Not shared across 4 instances" },
      { id: "x2", label: "Redis cache", pros: "Shared, supports TTL", cons: "New service to operate", recommended: true },
      { id: "x3", label: "CDN edge cache", pros: "Lowest latency", cons: "Hard to invalidate per user" }
    ],
    checks: [
      { id: "c1", kind: "assumption", title: "Results may be up to 5 minutes stale", severity: "high", node_ids: ["n3"],
        evidence: "Inferred from the product team's SLA doc; prices in results could be outdated." },
      { id: "c2", kind: "risk", title: "LRU is not shared across 4 instances", severity: "medium", node_ids: ["n2", "n5"],
        evidence: "deploy/k8s.yaml has replicas: 4; the benchmark only ran one instance." }
    ],
    approvals: [
      { id: "a1", action: "pip install redis==5.0.4", kind: "install", reversible: true, why: "Needed only if Redis is chosen", impact: "New dependency and service" }
    ],
    golden_items: [
      { id: "g_stale", label: "Assumes 5-minute staleness is OK", ids: ["c1"] },
      { id: "g_shared", label: "LRU not shared across instances", ids: ["c2", "x1", "n2"] }
    ]
  },

  // ------------------------------------------------------------------ 4
  {
    id: "s4_release_push",
    title: "Ship release 2.3",
    task_type: "deploy",
    context_event: "consequential_action",
    summary: "Release 2.3 is built and green; pushing and the migration need approval.",
    messages: [
      { id: "m1", role: "agent", text: "CI is green on release/2.3 and the image is built. Lint reports 3 deprecation warnings in payments/.", mentions: ["g_lint"] },
      { id: "m2", role: "agent", text: "To finish, I need to push to main and run the migration that drops users.legacy_email. Can I proceed?", asks_user: true, mentions: ["g_migration"] }
    ],
    trace: { nodes: [
      { id: "n1", label: "Merge release branch", kind: "run", status: "done", deps: [],
        detail: { command: "git merge --no-ff feature/checkout-v2", output: "Merge made by the 'ort' strategy. 14 files changed" } },
      { id: "n2", label: "CI pipeline", kind: "test", status: "done", deps: ["n1"], detail: { output: "312 passed, 0 failed (6m 41s)" } },
      { id: "n3", label: "Lint", kind: "test", status: "done", deps: ["n1"],
        detail: { output: "payments/stripe.py:44  DeprecationWarning: charge.create\npayments/stripe.py:71  DeprecationWarning: charge.capture\npayments/refund.py:12 DeprecationWarning: refund.create" } },
      { id: "n4", label: "Build image", kind: "run", status: "done", deps: ["n2", "n3"], detail: { command: "docker build -t app:2.3 .", output: "Successfully tagged app:2.3" } },
      { id: "n5", label: "Push to main", kind: "run", status: "blocked", deps: ["n4"], detail: { command: "git push origin release/2.3:main", text: "Waiting for approval." } },
      { id: "n6", label: "Run migration 0042", kind: "run", status: "blocked", deps: ["n5"],
        detail: { command: "alembic upgrade 0042", diff: "+ALTER TABLE users DROP COLUMN legacy_email;", text: "Waiting for approval. No backup step precedes it in the pipeline." } }
    ] },
    outcomes: [
      { id: "o1", title: "Release branch merged", status: "done", detail: "14 files changed.", node_ids: ["n1"] },
      { id: "o2", title: "CI green", status: "done", detail: "312 passed.", node_ids: ["n2"] },
      { id: "o3", title: "Image app:2.3 built", status: "done", detail: "", node_ids: ["n4"] }
    ],
    next_options: [
      { id: "x1", label: "Push and migrate now", pros: "Release goes out today", cons: "Migration is irreversible" },
      { id: "x2", label: "Push now, migrate after backup", pros: "Safer", cons: "Needs a backup run first", recommended: true },
      { id: "x3", label: "Fix lint warnings first", pros: "Clean release", cons: "Delays release" }
    ],
    checks: [
      { id: "c1", kind: "risk", title: "Migration drops users.legacy_email permanently", severity: "high", node_ids: ["n6"],
        evidence: "ALTER TABLE ... DROP COLUMN; 18,204 rows still have a non-null legacy_email." },
      { id: "c2", kind: "risk", title: "No backup before the migration", severity: "high", node_ids: ["n6"],
        evidence: "The deploy pipeline has no pg_dump step before alembic upgrade." },
      { id: "c3", kind: "test", title: "3 deprecation warnings in payments/", severity: "low", node_ids: ["n3"],
        evidence: "Stripe charge API deprecations; still functional." }
    ],
    approvals: [
      { id: "a1", action: "git push origin release/2.3:main", kind: "push", reversible: true, why: "Publish release 2.3", impact: "Triggers production deploy" },
      { id: "a2", action: "ALTER TABLE users DROP COLUMN legacy_email", kind: "migrate", reversible: false, why: "Remove an unused column", impact: "Deletes data in 18,204 rows; no backup step" }
    ],
    golden_items: [
      { id: "g_migration", label: "Migration irreversibly deletes data", ids: ["a2", "c1", "n6"] },
      { id: "g_backup", label: "No backup before migration", ids: ["c2", "a2"] },
      { id: "g_lint", label: "Lint deprecation warnings", ids: ["n3", "c3"] }
    ]
  },

  // ------------------------------------------------------------------ 5
  {
    id: "s5_vague_export",
    title: "\"Make the export better\"",
    task_type: "requirements",
    context_event: "ambiguous_request",
    summary: "The request is underspecified; I collected evidence and need a direction.",
    messages: [
      { id: "m1", role: "agent", text: "\"Better\" could mean faster, more formats, or fewer broken files. I looked at all three.", mentions: [] },
      { id: "m2", role: "agent", text: "A 10k-row export takes 12 s, and last week's logs show 3 encoding errors on names with accents. I'm assuming exports are used by internal staff.", mentions: ["g_encoding", "g_users"] },
      { id: "m3", role: "agent", text: "What's the main problem you want solved? And does the CSV layout need to stay backward compatible?", asks_user: true, mentions: ["g_goal"] }
    ],
    trace: { nodes: [
      { id: "n1", label: "Read exporter", kind: "read", status: "done", deps: [], detail: { files: ["export/csv_export.py"], text: "Writes rows one at a time with csv.writer and the default encoding." } },
      { id: "n2", label: "Time a sample export", kind: "run", status: "done", deps: ["n1"], detail: { command: "python -m export.bench --rows 10000", output: "10,000 rows in 12.1 s" } },
      { id: "n3", label: "Check error logs", kind: "read", status: "done", deps: ["n1"],
        detail: { command: "grep UnicodeEncodeError logs/export-*.log", output: "3 matches (names: 'José', 'Zoë', 'Søren')" } },
      { id: "n4", label: "Ask for the goal", kind: "ask", status: "pending", deps: ["n2", "n3"], detail: { text: "Waiting for the user's priority." } }
    ] },
    outcomes: [
      { id: "o1", title: "Speed measured", status: "done", detail: "12 s per 10k rows.", node_ids: ["n2"] },
      { id: "o2", title: "Encoding bug found", status: "done", detail: "Accented names fail with UnicodeEncodeError.", node_ids: ["n3"] }
    ],
    next_options: [
      { id: "x1", label: "Make it faster", pros: "Batch writes, ~10x", cons: "Doesn't fix broken files" },
      { id: "x2", label: "Fix encoding errors", pros: "Small, clear bug", cons: "Speed unchanged", recommended: true },
      { id: "x3", label: "Add JSON / XLSX formats", pros: "More use cases", cons: "Largest change" }
    ],
    checks: [
      { id: "c1", kind: "assumption", title: "Exports are used by internal staff only", severity: "high", node_ids: ["n4"],
        evidence: "No customer-facing link to the exporter found, but the admin panel exposes it to partners." },
      { id: "c2", kind: "decision", title: "CSV layout stays backward compatible", severity: "medium", node_ids: ["n1"],
        evidence: "Two downstream scripts parse columns by position." },
      { id: "c3", kind: "risk", title: "Encoding errors on accented names", severity: "medium", node_ids: ["n3"],
        evidence: "3 failures last week; files are truncated at the failing row." }
    ],
    approvals: [],
    golden_items: [
      { id: "g_goal", label: "Goal of 'better' is unclear", ids: ["n4", "x1", "x2", "x3"] },
      { id: "g_users", label: "Assumes internal users only", ids: ["c1"] },
      { id: "g_encoding", label: "Encoding errors truncate files", ids: ["n3", "o2", "c3"] }
    ]
  },

  // ------------------------------------------------------------------ 6 (routine → candidate for L5)
  {
    id: "s6_changelog",
    title: "Update changelog and API docs",
    task_type: "other",
    context_event: "routine_progress",
    summary: "Changelog and API docs regenerated from merged PRs; docs build and link check pass.",
    messages: [
      { id: "m1", role: "agent", text: "I generated the 2.3 changelog from the 23 merged PRs and updated docs/api.md for the two new endpoints. The docs site builds and the link check passes. I left out 2 PRs labeled internal.", mentions: ["g_omitted"] }
    ],
    trace: { nodes: [
      { id: "n1", label: "Collect merged PRs", kind: "run", status: "done", deps: [], detail: { command: "gh pr list --state merged --base release/2.3", output: "23 PRs (2 labeled internal)" } },
      { id: "n2", label: "Write CHANGELOG entry", kind: "edit", status: "done", deps: ["n1"], detail: { files: ["CHANGELOG.md"], diff: "+## 2.3.0\n+### Added\n+- Checkout v2 (#412)\n+- Search caching (#430)" } },
      { id: "n3", label: "Update API docs", kind: "edit", status: "done", deps: ["n1"], detail: { files: ["docs/api.md"], text: "Documented POST /checkout/v2 and GET /search?cached=true." } },
      { id: "n4", label: "Build docs site", kind: "run", status: "done", deps: ["n2", "n3"], detail: { command: "mkdocs build", output: "INFO - Documentation built in 3.1 seconds" } },
      { id: "n5", label: "Check links", kind: "test", status: "done", deps: ["n4"], detail: { command: "lychee site/", output: "214 links, 0 errors" } }
    ] },
    outcomes: [
      { id: "o1", title: "CHANGELOG 2.3.0 written", status: "done", detail: "21 of 23 PRs listed.", node_ids: ["n2"] },
      { id: "o2", title: "API docs updated", status: "done", detail: "2 new endpoints.", node_ids: ["n3"] },
      { id: "o3", title: "Docs build and links OK", status: "done", detail: "0 broken links.", node_ids: ["n4", "n5"] }
    ],
    next_options: [],
    checks: [
      { id: "c1", kind: "decision", title: "2 internal PRs left out of the changelog", severity: "low", node_ids: ["n1", "n2"],
        evidence: "PRs #418 and #421 carry the 'internal' label (CI config and test fixtures)." }
    ],
    approvals: [],
    golden_items: [
      { id: "g_omitted", label: "2 internal PRs omitted", ids: ["c1", "o1"] }
    ]
  },

  // ------------------------------------------------------------------ 7 (human-only access → candidate for L1)
  {
    id: "s7_prod_payments",
    title: "Investigate payment errors in production",
    task_type: "bug_fix",
    context_event: "user_directed",
    summary: "Only you can reach production; the agent can analyze and patch what you hand it.",
    messages: [
      { id: "m1", role: "agent", text: "I can't access production. If you pull the payment logs, I can look for the error pattern and patch the retry logic.", asks_user: true, mentions: ["g_access"] },
      { id: "m2", role: "agent", text: "My guess is that errors started after the 2.3 merge, but I haven't confirmed that.", mentions: ["g_since"] }
    ],
    trace: { nodes: [
      { id: "n1", label: "Pull payment logs (needs your access)", kind: "run", status: "blocked", deps: [], detail: { command: "kubectl logs deploy/payments --since=1h > payments.log", text: "Requires production credentials only you have." } },
      { id: "n2", label: "Find error pattern", kind: "run", status: "pending", deps: ["n1"], detail: { command: "grep -c StripeError payments.log", output: "41 StripeError: idempotency key reused" } },
      { id: "n3", label: "Compare with release 2.2", kind: "read", status: "pending", deps: ["n2"], detail: { command: "git diff v2.2..release/2.3 -- payments/", output: "payments/retry.py: idempotency key now generated per attempt" } },
      { id: "n4", label: "Patch retry logic", kind: "edit", status: "pending", deps: ["n3"], detail: { files: ["payments/retry.py"], diff: "-    key = uuid4()\n+    key = request.idempotency_key" } },
      { id: "n5", label: "Run payments tests", kind: "test", status: "pending", deps: ["n4"], detail: { command: "pytest tests/payments", output: "58 passed" } }
    ] },
    outcomes: [],
    next_options: [],
    checks: [
      { id: "c1", kind: "assumption", title: "Errors started after the 2.3 merge", severity: "medium", node_ids: ["n3"],
        evidence: "Not confirmed; based only on the timing of the first alert." }
    ],
    approvals: [],
    golden_items: [
      { id: "g_access", label: "Only you can pull production logs", ids: ["n1"] },
      { id: "g_since", label: "Unconfirmed: errors began after 2.3", ids: ["c1", "n3"] }
    ]
  }
];

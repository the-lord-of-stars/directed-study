# Pre-specified sequential-update test (written 2026-10-07T09:17:33Z, before labelling the extension users or running the test)
Goal: do interactions carry signal for dynamically adjusting a per-user answerability profile? (operational "answer ability", NOT verified knowledge)
Data: all users with >=25 question-reply items (up to 42), 25 items each, evenly spaced over their timeline, ordered by time.
Target y_t: reply to agent question t is labelled outcome=adequate (1) vs not (0). Primary population: items with category in {requirement_fact, technical_decision, environment_access, domain_expertise}. Secondary: all items.
Predictions for item t use only items before t (and persona of the user's most recent EARLIER session; falls back to global if none). Predict from the 3rd item of the user onward.
Models: M0 global rate (leave-one-user-out). M1 static persona rate (leave-one-user-out). M2 running per-user Beta (prior = M0, strength s=4). M3 persona-initialised Beta (prior = M1, s=4). M4 per-category profile: category Beta shrunk to the user's own running rate (lambda=3). M5 control: M2 using ANOTHER randomly chosen user's history (same length) -- tests whether benefit is user-specific.
Metrics: log loss and Brier, per-user means, differences paired by user, 95% CI by user-clustered bootstrap (2000). No tuning on test; s and lambda fixed; sensitivity s in {2,8}.
Hypotheses (supported if the CI of loss difference excludes 0 in the stated direction):
 HA: loss(M2) < loss(M1)  [dynamic update beats static persona]
 HB: loss(M2) < loss(M5)  [benefit is user-specific]
 HC: loss(M3) <= loss(M2) [persona prior adds nothing harmful/adds]
 HD: loss(M4) < loss(M2)  [category-specific profile adds]
Caveats stated in advance: items are sparsely sampled; the signal may reflect behavioural persistence rather than knowledge; adequate-rate is high so power is limited.

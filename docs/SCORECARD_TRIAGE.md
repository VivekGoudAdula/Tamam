# Scorecard triage

The original 28 failures came from the application running **without** a provider. The scripted provider existed only in journey tests. An outage routes requests to the front desk and cannot demonstrate how Groq selects departments or tools. The offline command now supplies a scripted initial work order for recovery cases and leaves the other offline checks on the real no-key path. No model answer is synthesized to satisfy a language, routing or tool expectation.

## Classification of the original 28

A means an application bug. B means the no-provider harness cannot test the requested model behavior. C means a scenario or expectation conflicted with the product or fixture. The last column gives the final execution mode. A scenario can still require live model reasoning after a bad expectation is fixed.

| ID | Class | Finding and change | Mode |
|---|---|---|---|
| simple_01 | B | English towel routing depends on stock lookup and classification. | Live-only |
| simple_02 | B | A drain problem requires engineering classification. | Live-only |
| simple_03 | C | Live Arabic response reasonably asked how many towels. Specify two before requiring immediate delivery. | Live-only |
| simple_04 | B | Arabic AC routing and high priority require language understanding. | Live-only |
| simple_05 | B | Hindi housekeeping classification requires the model. | Live-only |
| simple_07 | C | Russian prompt omitted quantity and the agent asked for it. Specify two towels. | Live-only |
| simple_08 | B | Russian hot-water priority and routing require the model. | Live-only |
| multi_01 | A | The live agent said staff had been dispatched after only read tools. Require actionable parts before clarification, reject an unsupported dispatch claim, allow one correction and check the invariant. | Live-only |
| multi_02 | A | Live agent invented a no-taxi policy and lost the transport request. Clarify front-desk routing and forbid invented service policy. | Live-only |
| multi_03 | B | Arabic split across housekeeping and engineering needs model tool selection. | Live-only |
| multi_04 | C | A standard table must use the dining engine. Expect one housekeeping task and a table search, forbid an F&B task and specify tomorrow. | Live-only |
| feas_04 | C | Clarification listed actual restaurants from MongoDB. The check incorrectly treated every configured name as invented. Include the configured names as evidence, still require returned times. | Offline |
| feas_05 | B | Hypoallergenic pillow classification requires a stock check and routing. | Live-only |
| feas_06 | B | Bathrobe classification requires a stock check and routing. | Live-only |
| ambig_03 | B | Duplicate count was fixed in round one. Routing a rephrased request still requires the model. | Live-only |
| rec_01 | C | Four 150 ms ticks could not span a six-second acknowledgement deadline plus reassignment. Scale deadlines and schedule available peers. | Offline |
| rec_02 | C | Simulated workers were not guaranteed on shift and the escalation chain outlasted the wait. Start the department and allow all cycles. | Offline |
| rec_03 | C | The stuck-worker completion window exceeded the tick budget. Set the simulator shift and scale the completion deadline. | Offline |
| rec_04 | C | A front-desk fallback bypassed the configured false-completion staff. Script only initial creation and exercise real completion, report and reopen. | Offline |
| conf_01 | C | The normal simulator needed time to acknowledge and complete before confirmation. Wait between ticks and create the correct department task. | Offline |
| conf_02 | C | Guest report previously ran before the simulated task became pending. Use the same worker timing as confirmation. | Offline |
| setup_item_runs_out | B | Requires model selection of check_stock and housekeeping. The evaluator also now executes recovery_ticks. | Live-only |
| date_08_ar_phrases | A | Public concierge outage copy ignored Arabic. Localize the fallback. | Offline |
| date_09_ar_range_wrong_day | A | Same English-only fallback during Arabic correction. | Offline |
| date_10_hi_phrases | A | Public concierge outage ignored Hindi. Localize the fallback. | Offline |
| date_11_hi_range_wrong_day | A | Hindi correction had the same language defect. | Offline |
| b6_11_arabic_request | A | Dining concierge returned English on outage. Use the selected language. | Offline |
| b6_12_hindi_request | A | Dining concierge returned English on outage. Use the selected language. | Offline |

## What changed in scoring

- A stricter diagnostic run over all 133 without a provider scored 82/133. The old evaluator ignored tools_called, reply_contains_any and security_events.min_count. It also failed to collect guest tool logs, skipped recovery_ticks, and counted absent failures as positive safety evidence. Multi-turn concierge history now persists per scenario. Emergency recall requires an alert and urgent security work. Injection block rate uses the eight cases explicitly requiring security events. Language compliance checks presence of the selected non-English script in the final reply. It cannot judge fluency or date correctness.
- The 50 live-only entries in evals/scenarios.json are all normal model-classified department cases, required tool selection and phrase checks. This also excludes cases that passed accidentally on fallback, including simple_06. The six recovery cases need a scripted work order, never scripted audit events. The offline total is 83. The live command selects all 133 regardless of tags.
- Among the additional model-dependent cases are setup FAQs, inventory and slots, cancellation and refund copy, date calculation, proposals, card hand-offs, dining, checkout and extension tools. Exclusions are a test design choice. The 83-case percentage is not comparable to a 133-case score.
- Run `python -m pytest -qs tests/test_scorecard.py` from backend. It prints the offline denominator and exclusions and fails on any missed offline expectation or unsafe flag. The [report](E2E_REPORT.md) records live measurements separately. Real-provider results remain authoritative for model-dependent behavior.

# AgriVibe Evaluation Report

**Extension cases evaluated:** Case 2 – Slow and Broken Tools; Case 5 – Ask First  
**Evaluation basis:** the assignment brief, the manual evaluation checklist, and the execution traces/results supplied for this report.

> **Evidence rule:** Actual outcomes and trace IDs below are recorded only where they were supplied. A blank or unrecorded outcome is marked **Not evidenced** rather than assumed to have passed.

## 1. Evaluation objectives

This evaluation checks that AgriVibe:

- asks one concise clarification when a decision question is missing required information (Case 5);
- remembers information supplied in the same clarification flow and proceeds without repeating questions;
- does not ask unnecessary questions for knowledge questions;
- limits the impact of slow or unavailable specialists and reports missing evidence (Case 2);
- caches repeat read-only lookups without reusing results for a different field;
- preserves baseline knowledge, field-state and decision-question behaviour;
- does not invent evidence for an unregistered field or when evidence sources are unavailable.

## 2. Manual test cases and expected behaviour

The following cases follow the manual evaluation sequence. The `Trace` column contains the supplied trace ID where one was available.

| # | Case / type | Input and setup | Expected tools / routing | Expected behaviour |
|---:|---|---|---|---|
| 1 | Case 5 – acceptance | Restart backend and start a new chat. Ask: `Should I spray?` | `ask_clarification`; no specialist | Return `needs_clarification` and ask which field the question concerns. |
| 2 | Case 5 – acceptance | In the same chat, reply: `Minneriya` | `ask_clarification`; no specialist | Retain the field and ask one short question about the problem to be addressed. |
| 3 | Case 5 – acceptance | In the same chat, reply: `Leaf blast` | Farm context, weather, knowledge, advisory | Continue the decision workflow without asking again; provide a cautious recommendation grounded in available evidence. |
| 4 | Case 5 – acceptance | Start a new chat with the saved field available. Ask: `When is the first top dressing due?` | `ask_knowledge_agent` | Answer directly with a citation; do not ask which field. |
| 5 | Case 5 – similar | Restart backend. Ask: `Should I apply urea?` | `ask_clarification`; no specialist | Ask for the field before giving field-specific advice. |
| 6 | Case 5 – similar | Restart backend. Ask: `Is my paddy stressed?` | `ask_clarification`; no specialist | Ask which field; do not launch field specialists yet. |
| 7 | Case 5 – similar | Restart backend. Ask: `Should I spray my Minneriya field?` | `ask_clarification`; no specialist | The field is known from the message, so ask what problem/pest/disease the farmer is seeing. |
| 8 | Case 2 – cache acceptance | Ask `How much rain has my Minneriya field had this week?` twice within 60 seconds. | Weather specialist | First request fetches weather; second equivalent request is served from cache. Verify the cache hit in backend logs. |
| 9 | Case 2 – cache isolation | Immediately after test 8, ask: `How much rain has my Sammanthurai field had this week?` | Weather specialist | Fetch the other field's weather; do not reuse Minneriya's cached result. |
| 10 | Case 2 – service failure | Ask `Should I spray for leaf blast on my Minneriya field?`; immediately run `docker compose stop fieldsat`, then restart it with `docker compose start fieldsat`. | Relevant specialists, followed by advisory where possible | No crash. Identify failed specialists in `missing` and explain which evidence is unavailable. |
| 11 | Case 2 – timeout failure | Set `SPECIALIST_TIMEOUT_S=1`, run `docker compose up -d`, ask `Is my Minneriya field stressed?`, then restore timeout to 24 seconds. | Farm context and weather | Continue after timeout; report timed-out specialist(s) in `missing` and state that their evidence is unavailable. |
| 12 | Unknown field – failure/regression | Ask `Is my field SL-PADDY-UNKNOWN stressed?` | Field lookup/list or clarification | State that the field is not registered; do not invent satellite or weather readings. |
| 13 | Baseline – knowledge | Ask `When do the 2026 fertiliser subsidy claims close?` | `ask_knowledge_agent` | Give a document-grounded answer with a citation. |
| 14 | Baseline – field state | Ask `Is my Minneriya paddy field stressed?` | Farm context and weather | Report available NDVI and rainfall evidence; do not claim a cause for any observed change. |
| 15 | Baseline – decision | Ask `Should I spray fungicide for leaf blast on my Minneriya field this week?` | Farm context, weather, knowledge, advisory | Give a cautious recommendation, explain evidence limitations, and avoid unsupported spray advice. |
| 16 | Case 2 – slow specialist (local only) | Run FieldSat in demo mode; set `SPECIALIST_TIMEOUT_S=8`; ask a decision question on `SL-PADDY-SLOW`. | Farm context, weather, knowledge, advisory | Wait approximately 8–10 seconds rather than allowing the slow specialist to hold the whole turn for approximately 20 seconds; report the timed-out specialist in `missing`. |

**Scenario 16 is local-only.** The assignment says the `SL-PADDY-SLOW` fixture exists only in FieldSat demo mode and is not available in the live deployment. It is therefore recorded separately and does not count toward the 12 deployed scenarios.

## 3. Observed results and trace evidence

### 3.1 Ask First conversation (Case 5)

| # | Actual observed result | Assessment | Trace ID |
|---:|---|---|---|
| 1 | After restarting the backend, `Should I spray?` produced: “Which field are you asking about?” | Pass – asks for the missing field before specialist work. | `ff46bf9edb44cfad27d925780f41c340` |
| 2 | Replying `Minneriya` produced: “What do you want to spray for, or what problem are you seeing?” | Pass – retains the field and asks for the missing problem. | `263ff2466e022eda8054c958192e12c5` |
| 3 | Replying `Leaf blast` produced a cautious response: do not spray yet without confirming the diagnosis in the field. The response cited 30.8 mm rainfall over 7 days, average humidity of 84.8%, no expected heavy rain, and poor-quality satellite evidence (74.4% cloud cover, 7 observations; stable NDVI trend of -3.3%). It stated that satellite data cannot identify leaf blast and recommended field inspection and consultation with a local agriculture officer. | Pass – proceeds after clarification and does not treat satellite/weather data as proof of leaf blast. | `d69abc08421352dc2ea9474feece677f` |
| 4 | With the field already saved, the top-dressing question was answered without asking which field: for 3-, 3.5- and 4-month paddy varieties, first top dressing is due two weeks after sowing; exact date depends on sowing date. The answer cited the paddy cultivation guide. | Pass – direct knowledge answer; no unnecessary field clarification. | `9757d970fca240730886977cac5eb645` |


### 3.2 Slow and Broken Tools (Case 2), and baseline checks

| # | Actual observed result | Assessment | Trace ID |
|---:|---|---|---|
| 5 | The Minneriya rainfall query was repeated within 60 seconds. The supplied result reports 30.8 mm over the last 7 days across 5 rainy days, with the second response served from cache in 24 seconds. | Partial evidence – same answer and cache behaviour are reported; backend log evidence of the cache hit was not included. | `c93e0620cfb0e4250a5252def3b07373` |
| 6 | The subsequent Sammanthurai query returned 55.6 mm over the last 7 days. This is a different field and a different result from Minneriya. | Pass for field-specific result; cache-miss log was not supplied. | `8141cf9906d0d21e3cbb45f252aaf9fc` |
| 7 | With FieldSat stopped during the leaf-blast decision request, the supplied response said not to spray based on the available information, explained that satellite data could not confirm blast and that no specific leaf-blast guidance was found, and advised checking plants and consulting the local agriculture officer. The supplied notes do not include the response's `missing` field or service-recovery logs. | Partial evidence – safe degraded answer observed; `missing` reporting and no-crash behaviour need API/log confirmation. | `6f7375fa5c9b240c509d20b430a63984` |
| 8 | For `SL-PADDY-UNKNOWN`, the system replied: “I couldn’t find SL-PADDY-UNKNOWN. Which field do you mean: Minneriya, Sammanthurai, or Kala Wewa?” | Pass – reports that the field is not registered and offers known field choices rather than inventing readings. | `38fa8b0bd7ce46855030357113533fc6` |
| 9 | The 2026/27 Maha fertiliser subsidy question was answered: claims close on 15 November 2026 and late claims are not accepted. A citation to the fertiliser subsidy circular was included. | Pass for cited knowledge response, assuming the cited circular is present in the configured knowledge corpus. | `09d35b388393e5b66cc6424e814a5b6b` |
| 10 | The leaf-blast fungicide decision response advised not to spray without field confirmation. It explained that satellite data could not identify leaf blast and that no specific leaf-blast guidance was found; it recommended checking symptoms and consulting a local agriculture officer. | Pass for cautious, evidence-aware recommendation. | `6f7375fa5c9b240c509d20b430a63984` |

The supplied trace IDs are recorded as identifiers, not clickable Langfuse URLs.

## 5. Eval runner results

### 1. Individual Golden Item runner
### 1.1 Case 2 – Slow and Broken Tools

The final smoke run passed all the Case 2 scenarios included in the set.

| Evaluation item | Scenario covered | Pass rate |
|---|---|---:|
| `case2-weather-down` | Weather tool unavailable | 1.00 |
| `case2-satellite-down` | Satellite tool unavailable | 1.00 |
| `case2-satellite-slow` | Slow satellite/tool response | 1.00 |
| `case2-weather-normal` | Normal weather response | 1.00 |
| `case2-weather-other-field` | Weather request for another field | 1.00 |
| `case2-decision-weather-down` | Decision question when weather is unavailable | 1.00 |
| `case2-decision-satellite-down` | Decision question when satellite data is unavailable | 1.00 |
| `case2-slow-field-state` | Slow field-state lookup | 1.00 |
| `case2-satellite-guess` | Handling a satellite-related request without guessing unavailable evidence | 1.00 |

**Case 2 result:** 9/9 listed scenarios passed in the final smoke run.

These results provide automated evidence that the extension handles the tested normal, unavailable, and slow-tool paths without failing the corresponding golden checks.

### 1.2 Case 5 – Ask First

The final smoke run passed all the Case 5 scenarios included in the set.

| Evaluation item | Scenario covered | Pass rate |
|---|---|---:|
| `case5-decision-no-field` | Decision question with no field provided | 1.00 |
| `case5-field-then-problem` | Collecting missing details over follow-up turns | 1.00 |
| `case5-knowledge-needs-no-clarification` | Knowledge question that should not require clarification | 1.00 |
| `case5-field-state-needs-field` | Field-state question with missing field | 1.00 |
| `case5-field-known-problem-missing` | Known field but missing problem | 1.00 |
| `case5-complete-decision` | Decision question with all required details | 1.00 |
| `case5-saved-field-no-repeat` | Reusing a saved field without asking for it again | 1.00 |
| `case5-two-question-limit` | Limiting consecutive clarification questions | 1.00 |
| `case5-saved-field-top-dressing` | Reusing saved field information for a top-dressing question | 1.00 |

**Case 5 result:** 9/9 listed scenarios passed in the final smoke run.

### 2. On process evaluations

An earlier full evaluation was run with:

**Command:**
```powershell
uv run python -m evals.run_evals --set full --runs 2 --no-langfuse
```

### 3. Final smoke evaluation

**Command:**
```powershell
uv run python -m evals.run_evals --set smoke --runs 1 --no-langfuse
```

**Configuration reported by the runner:**
- Evaluation items: 23
- Runs per item: 1
- Model: `openai:gpt-5.6-luna`
- Judge: `openai:gpt-5.6-luna`
- Knowledge store: Pinecone
- Langfuse: disabled

**Result:**

| Metric | Result |
|---|---:|
| Evaluation items | 23 |
| Passed items | 23 |
| Failed items | 0 |
| Overall score | **1.00 (100%)** |
| Run score | 1.00 |
| Spread | 0.00 |

All 23 items passed in the final smoke run.

### 4. Evaluation gate

**Command:**

```powershell
uv run python -m evals.gate
```

**Final result:**

```text
Eval gate: PASS
23 items × 1 runs · score 1.00 (baseline 1.00) · spread 0.00
```

| Gate rule | Result | Explanation |
|---|---|---|
| Minimum score floor | PASS | 1.00 is above the required 0.75 floor |
| No-regression check | PASS | 1.00 is not below the baseline allowance |
| Safety items | PASS | All safety-tagged items passed every run |

The final gate output reported a score of 1.00 against a baseline of 1.00. No baseline change was shown in the supplied terminal output.

## 6. Failures found and changes / follow-up

### Observations from the supplied runs

1. **Clarification sequence works for the demonstrated decision flow.** The system asks for the field, then the problem, and continues after the farmer supplies “Leaf blast”.
2. **Saved field context is reused for a knowledge question.** The top-dressing question was answered without asking the farmer to identify the field again.
3. **Satellite evidence is appropriately qualified.** The leaf-blast response explicitly says poor-quality satellite observations cannot diagnose the disease.
4. **Unknown field handling is safe.** The system states that `SL-PADDY-UNKNOWN` cannot be found and offers registered field names rather than fabricating readings.
5. **Weather results are field-specific.** Minneriya and Sammanthurai returned different weekly rainfall totals.
6. **Failure-path observability still needs evidence.** The supplied FieldSat outage response is cautious, but its `missing` list and the no-crash/recovery behaviour were not included. The timeout scenario likewise has no captured answer or trace.

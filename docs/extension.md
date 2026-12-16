# AgriVibe Extensions

This extension implements two cases:

- **Case 2: Slow and Broken Tools.** Time limits, missing-information reporting and a tool cache.
- **Case 5: Ask First.** One short clarifying question before any specialist runs.

## 1. The problem

**Slow and broken tools.** In the baseline, one slow tool makes the farmer wait for it, a broken tool can produce a confusing answer, and the same lookup runs again and again.

**Missing details.** A question such as "Should I spray?" names no field and no crop problem. Running specialists on it wastes time and tokens, and invites a guess.

## 2. Case 2 design

### 2.1 Time limit per specialist

Each specialist run is wrapped in `asyncio.wait_for` with `SPECIALIST_TIMEOUT_S` (default 20 seconds) in `agents/orchestrator/tools.py`. This includes the Advisory Agent. On timeout the run is cancelled, a finding with empty `data` is saved, and the orchestrator carries on. Specialists called in parallel each have their own limit.

### 2.2 Reporting missing information

A specialist that times out, raises, or returns no tool data records a `specialist_missing` event. `ChatService` turns these events into the `missing` list in the `/chat` response and appends a plain notice to the answer, for example "I couldn't retrieve the weather information."

The notice is added by code, so it does not depend on the model remembering to say it.

### 2.3 Tool cache

`core/tool_cache.py` is agent middleware that caches `get_weather_context`, `get_satellite_analysis` and `search_knowledge`.

- The key is the tool name plus its arguments. For FieldSat tools, the field ID comes from the runtime context, so one field's result is never served for another.
- Entries live for `TOOL_CACHE_TTL_S` (default 60 seconds). `0` turns the cache off.
- Results with `status="error"` are not stored.
- The cache holds at most 1024 entries and drops the one closest to expiry when full.
- It is shared by all farmers. This is acceptable because these results depend on the field or the query, not on who asks.

### 2.4 Settings

Both settings are validated by Pydantic: the timeout must be above 0 and the TTL must be 0 or more. An invalid value stops the app at startup with an error naming the setting.

## 3. Case 5 design

### 3.1 What each question type needs

| Question type | Needed before specialists run |
|---|---|
| Knowledge | Nothing |
| Field state | Field |
| Decision | Field and crop problem |

A field saved from an earlier conversation counts as known.

### 3.2 How the question is asked

The orchestrator has an `ask_clarification` tool. It returns the question as the reply and ends the turn. `/chat` then returns `status: "needs_clarification"`, the question in `clarification`, and the `thread_id`. The farmer's reply on the same thread continues with the conversation history, so known details are not asked again.

### 3.3 Guarantees enforced in code

- **No specialist runs alongside a question.** `ClarificationGate` blocks `save_requirements` and every `ask_*` specialist if the model calls them in the same step as `ask_clarification`.
- **At most two questions in a row.** `clarification_count` is kept in thread state. A third attempt returns a request to send the field and problem together, with no question. The count resets after a turn that does not ask for clarification.

Deciding *whether* a detail is missing is left to the model, guided by the orchestrator prompt and tool description.

## 4. Where it plugs into AgriVibe

| File | Change |
|---|---|
| `config.py` | `specialist_timeout_s`, `tool_cache_ttl_s` |
| `core/tool_cache.py` | New cache middleware |
| `dependencies.py` | Builds the shared cache and passes the timeout to the orchestrator |
| `agents/weather`, `agents/farm_context` | Accept the cache middleware |
| `agents/orchestrator/tools.py` | Timeouts, missing findings, `ask_clarification` |
| `agents/orchestrator/agent.py` | `ClarificationGate` |
| `service/chatting.py` | Builds `missing`, `status` and `clarification` |
| `models/chat.py` | New response fields |

The routing by question type is unchanged. Case 5 adds one check before it: are the needed details known?

## 5. Guardrails and evaluation

The baseline guardrails stay in place. The cache sits inside the specialist guardrails and `FieldSatReport`, so a cached result still passes back through them.

- **Unit and route tests:** `tests/test_tool_cache.py` covers cache hits, separate keys, errors, expiry and invalid settings. `tests/test_chat.py` covers failures, timeouts, the clarification flow, the two-question limit and blocked parallel calls.
- **Golden set:** 9 items for Case 2 and 9 for Case 5 in `evals/golden.jsonl`.

Results are recorded in `docs/evaluation.md`.

## 6. Alternatives considered

| Decision | Chosen | Alternative | Why |
|---|---|---|---|
| Time limit | Per specialist | One limit for the whole request | A request limit loses the findings that did arrive |
| Cache level | Tool results | Whole answers | Answers depend on the conversation; tool results depend only on their inputs |
| Cache storage | In memory | Redis | One backend worker, so another service adds cost without benefit |
| Clarification | A tool plus middleware | LangGraph `interrupt()` | Keeps `/chat` as ordinary request and response |
| Detecting gaps | The orchestrator model | A separate classifier or keyword rules | No extra model call, and keywords miss natural phrasing |

## 7. Trade-offs

- A short timeout answers sooner but drops more specialists. A long one is more complete but slower.
- A longer cache lifetime saves calls but can serve older weather data.
- Asking first avoids guesses but costs the farmer an extra message.
- Letting the model judge what is missing is flexible but can vary between runs.

## 8. Known limitation

**8 second timer is not good for all the agents**
An 8-second timeout is not sufficient for all agents. Based on my testing, agents typically take around 20–24 seconds to generate a response. With an 8-second limit, responses become inconsistent, and some agents time out before they can provide a proper answer.

I think we should gradually increase the timeout as a first step, allowing agents enough time to complete their tasks and produce more reliable results as usage increases.

**The time limit covers each specialist, not the whole request.** The orchestrator's own model calls have no limit from this setting, and specialists called one after another add their limits together. A turn can therefore take much longer than `SPECIALIST_TIMEOUT_S`. A request-wide deadline, shared out between the steps, would address this.
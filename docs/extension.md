# Extension design: Ask First (Case 5)

## Problem

A decision such as "Should I spray?" is not safe to answer when AgriVibe does not know
which field or crop problem the farmer means. AgriVibe doesn't know which field or what's wrong with the crop. Running all the agents anyway would mean guessing or wasting effort on a vague question.

## Behavior

| Question type | Required details before specialists run |
|---|---|
| Knowledge ("what's the urea rate?") | None |
| Field state ("is my field stressed?") | The field |
| Decision ("should I spray?") | The field and the crop problem |

If a required detail is absent, the orchestrator calls `ask_clarification` alone. `/chat`
returns `status: "needs_clarification"`, the short text in `clarification`, the answer,
and the same `thread_id`. The farmer's reply on that thread is added to the conversation;
the orchestrator can use earlier answers rather than asking for them again. The saved
farmer field also counts as known. At most two consecutive clarification questions are
allowed; after that, AgriVibe explains which details to send together instead of asking
another question.

## Rules it follows
If the farmer's field is already saved, it never asks about the field.
It asks at most two questions in a row. After that, it tells the farmer which details to send all at once, so there's no endless loop.

## How it's built
A new tool, ask_clarification, ends the turn right away with the question (it's a "direct return" tool).
ClarificationGate is a safety net. If the model wrongly tries to call a specialist in the same step as asking a question, the gate blocks it.
A counter in the thread state tracks how many questions in a row were asked.
The frontend just learned to display the new fields

## Where it plugs in

```mermaid
flowchart LR
    Farmer --> UI[Gradio chat]
    UI -->|POST /chat, thread_id| API[Chat API]
    API --> Service[ChatService]
    Service --> Orchestrator
    Orchestrator -->|required detail missing| Clarify[ask_clarification]
    Clarify -->|status needs_clarification, same thread| UI
    UI -->|reply with same thread_id| Orchestrator
    Orchestrator -->|details complete| Save[save_requirements]
    Save --> Specialists[Weather / Farm Context / FieldOracle]
    Specialists --> Advisory[Advisory Agent]
    Advisory --> UI
    Store[(Saved farmer field)] --> Orchestrator
    Checkpointer[(In-memory thread state)] --> Orchestrator
```

`AgriVibeState` stores the clarification count alongside the existing thread state.
`ask_clarification` updates that count and is a direct-return tool, so the graph ends
with the question instead of proceeding to a specialist. `ClarificationGate` also blocks
specialist and requirement-saving tools if the model mistakenly requests them in the same
tool-call batch. `ChatService` derives the API status from the tool call and clears an
old clarification count after a normal answer.

The UI's response model accepts the new fields, and its evidence panel shows a follow-up
step without implying a specialist ran. No new environment variable or database is
required.

## Alternatives and trade-offs

- **Ask the farmer to name an agent or call a new endpoint:** rejected; routing remains
  the orchestrator's responsibility and the existing `/chat` thread contract is reused.
- **Deterministic keyword parser:** rejected because recognizing crop problems and
  interpreting follow-up answers from natural language would be brittle and duplicate
  the orchestrator's language understanding.
- **Persist paused threads in a database:** not included. The project baseline uses an
  in-memory LangGraph checkpointer; a backend restart still loses pending clarification
  threads, like other chat history.
- **Two-question cap:** once the cap is reached, the system asks the farmer to provide
  the missing details together. This avoids an unbounded clarification loop but may
  require the farmer to restate a detail.

## Verification

Focused tests cover a missing field, the field-then-problem sequence on one thread,
the two-question cap, specialist suppression, response schema, and frontend display.
The Case 5 golden items cover the acceptance examples and related variations, including
multi-turn status and per-turn tool trajectories. Run from `backend/`:

```powershell
uv run pytest tests/test_chat.py tests/test_eval_harness.py
uv run python -m evals.run_evals --set case5 --runs 2 --no-langfuse
```

The frontend tests can be run from `frontend/`:

```powershell
uv run pytest tests/test_models.py tests/test_messages.py tests/test_handlers.py
```

Run the deployed-frontend manual scenarios and capture Langfuse trace links in
`docs/evaluation.md` before treating the assignment's deployment evaluation requirement
as complete.

# AgriVibe Architecture (Extended)

This document shows how the extended AgriVibe is built. The diagrams use Mermaid and render on GitHub.

Extension cases built on top of the baseline:

- **Case 2: Slow and Broken Tools.** Time limit per specialist, a `missing` list, a tool result cache.
- **Case 5: Ask First.** One short clarifying question before any specialist runs.

---

## 1. System and deployment view

One EC2 server runs three containers. Only the frontend is public.

```mermaid
flowchart TB
    F([Farmer browser]) -->|"HTTP :7860 (public)"| FE

    subgraph EC2["AWS EC2 server - Docker Compose network"]
        FE["Frontend<br/>Gradio :7860"]
        BE["Backend<br/>FastAPI :8000<br/>orchestrator + 4 specialists"]
        FS["FieldSat MCP server<br/>:8001"]
        FE -->|"HTTP /chat, /feedback"| BE
        BE -->|"MCP over HTTP"| FS
    end

    BE -->|"search + rerank"| PC[("Pinecone<br/>FieldOracle index")]
    BE -->|"LLM calls"| OAI[OpenAI]
    BE -->|"traces + scores"| LF[Langfuse]
    FS --> OM[Open-Meteo]
    FS --> COP[Copernicus Sentinel-2]

    SG{{"Security group:<br/>7860 open, SSH from my IP only"}} -.-> EC2
```

Rules:

- The frontend calls the backend over HTTP only.
- The backend calls FieldSat over MCP only.
- Backend (8000) and FieldSat (8001) are not reachable from the internet.
- Secrets live in a `.env` file on the server.

---

## 2. Architecture (single chat)

The farmer talks only to the orchestrator. The orchestrator calls specialists as tools and keeps central memory.

```mermaid
flowchart TB
    F([Farmer]) --> UI[Gradio frontend]
    UI -->|"POST /chat: message, user_id, thread_id"| API["ChatService"]

    API --> GR["Guardrails<br/>moderation, phone redaction,<br/>call limits, dose check"]
    GR --> ORC["Orchestrator agent<br/>ClarificationGate + remember_the_farm"]

    ORC <--> MEM[("Central memory<br/>requirements, findings,<br/>clarification_count, saved field")]

    ORC -->|ask_clarification| CL["Clarifying question<br/>status: needs_clarification"]
    ORC -->|list_fields| FSL[FieldSat list_fields]
    ORC -->|save_requirements| MEM
    ORC -->|ask_weather_agent| WX[Weather Agent]
    ORC -->|ask_farm_context_agent| FC[Farm Context Agent]
    ORC -->|ask_knowledge_agent| KN["Agri Knowledge Agent<br/>FieldOracle"]
    ORC -->|"ask_advisory_agent<br/>return_direct"| ADV[Advisory Agent]

    WX --> CACHE1{{"ToolResultCache"}} -->|"get_weather_context"| FS[FieldSat MCP]
    FC --> CACHE2{{"ToolResultCache"}} -->|"get_satellite_analysis"| FS
    KN --> CACHE3{{"ToolResultCache"}} -->|"search_knowledge"| PC[("Pinecone + reranker")]

    WX -.->|finding| MEM
    FC -.->|finding| MEM
    KN -.->|finding| MEM
    MEM -.->|"all findings"| ADV

    API -->|"answer, status, tools_called,<br/>requirements, findings,<br/>missing, trace_id, guardrails"| UI
    API -.-> LF[Langfuse trace per turn]
```

Routing by question type (decided by the orchestrator prompt):

| Question type | Example | Specialists |
| --- | --- | --- |
| Knowledge | "What is the urea rate for Bg 352?" | Knowledge only |
| Field state | "Is my Minneriya field stressed?" | Farm Context + Weather |
| Decision | "Should I spray this week?" | Farm Context + Weather + Knowledge, then Advisory |
| Decision, detail missing | "Should I spray?" | `ask_clarification` only, no specialist |

---
Key points in Case 2:

- Cache key is the tool name plus its arguments. For FieldSat tools the `field_id` comes from the runtime context, so a different field is never served from cache.
- Failed calls (`status="error"`) are never cached.
- A timeout or error gives a finding with empty `data`. The orchestrator carries on with the evidence it has.
- `/chat` returns `missing`, for example `["weather"]`, and the answer says what was unavailable.

---

The orchestrator asks at most two questions in a row, and only before any specialist runs.

How it is wired:

- `ask_clarification` is a `return_direct` tool. It increments `clarification_count` in state.
- `ClarificationGate` middleware ends the turn after a question and blocks specialist calls in the same model step.
- At `MAX_CLARIFICATION_QUESTIONS = 2` the tool returns a fixed message instead of a third question.
- A saved field in the store means the field question is skipped.
- `ChatService` sets `status` to `needs_clarification` when `ask_clarification` was called, and resets the count after a normal answer.

---

## Where each piece lives in the code

| Piece | File |
| --- | --- |
| Settings, including `SPECIALIST_TIMEOUT_S`, `TOOL_CACHE_TTL_S` | `backend/src/agrivibe/config.py` |
| Tool cache | `backend/src/agrivibe/core/tool_cache.py` |
| Wiring of agents, cache and timeout | `backend/src/agrivibe/dependencies.py` |
| Specialist tools, timeout, `ask_clarification` | `backend/src/agrivibe/agents/orchestrator/tools.py` |
| Orchestrator and `ClarificationGate` | `backend/src/agrivibe/agents/orchestrator/agent.py` |
| `missing`, `status` in the response | `backend/src/agrivibe/service/chatting.py`, `models/chat.py` |
| Weather and Farm Context agents (cache attached) | `backend/src/agrivibe/agents/weather/agent.py`, `farm_context/agent.py` |
| Fakes for tests | `backend/tests/fakes.py` |
| Tests | `backend/tests/test_tool_cache.py`, `test_chat.py` |
| Golden set and harness | `backend/evals/golden.jsonl`, `harness.py` |
| Frontend contract | `frontend/api/models.py` |


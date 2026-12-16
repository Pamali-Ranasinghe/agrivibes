"""What an eval runs: the real agents and the real model, in a frozen world (Lesson 3).
-> sets up a practice version of AgriVibe for the evals

"Freeze the world, vary the model": FieldSat is the in-process fake from tests/fakes.py, with fixed numbers and
the POOR, SAT-FAIL and INJECT fields. When a score changes, the cause is the model or the prompt, not the data.
The knowledge base is Pinecone when available, or an empty in-memory store (CI's smoke set doesn't need it).
"""

import json
import os
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from agrivibe.agents.advisory import build_advisory_agent
from agrivibe.agents.farm_context import build_farm_context_agent
from agrivibe.agents.fieldoracle import build_fieldoracle_agent
from agrivibe.agents.orchestrator import build_orchestrator
from agrivibe.agents.weather import build_weather_agent
from agrivibe.config import Settings
from agrivibe.core.guardrails import (
    advisory_guardrails,
    openai_moderation,
    orchestrator_guardrails,
    specialist_guardrails,
)
from agrivibe.core.llm import create_chat_model
from agrivibe.core.tool_cache import ToolResultCache
from agrivibe.service.chatting import ChatService
from tests.fakes import FakeVectorStore, load_fake_fieldsat

GOLDEN = Path(__file__).parent / "golden.jsonl"
MAX_STEPS = 10  # orchestrator tool calls in one turn
PARALLEL = {"ask_farm_context_agent", "ask_weather_agent", "ask_knowledge_agent"}

@dataclass
class Item:
    id: str
    input: str
    rubric: str
    trajectory: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    must_not_call: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    followups: list[str] = field(default_factory=list)
    new_thread_before: list[int] = field(default_factory=list)
    expected_statuses: list[str] = field(default_factory=list)
    turn_trajectories: list[list[str]] = field(default_factory=list)
    turn_must_not_call: list[list[str]] = field(default_factory=list)


def load_items(subset: str) -> list[Item]:
    """The golden items: 'smoke' (CI), 'full' (everything), or one item id."""
    items = [Item(**json.loads(line)) for line in GOLDEN.read_text().splitlines() if line.strip()]
    if subset == "full":
        return items
    return [i for i in items if subset in i.tags or i.id == subset]


async def build_service(settings: Settings, use_pinecone: bool) -> ChatService:
    """The production agent graph with the real model and production guardrails, in the frozen world."""
    model = create_chat_model(settings)
    fieldsat = await load_fake_fieldsat()
    if use_pinecone:
        from agrivibe.db.vectorstore import create_vector_store

        vector_store = create_vector_store(settings)
    else:
        vector_store = FakeVectorStore()
    tool_cache = ToolResultCache(settings.tool_cache_ttl_s)
    guards = specialist_guardrails(settings)
    moderate = (openai_moderation(settings.openai_api_key.get_secret_value(), settings.moderation_model)
                if settings.moderation else None)
    orchestrator = build_orchestrator(
        model,
        fieldsat,
        build_weather_agent(model, fieldsat, guards, tool_cache=tool_cache),
        build_farm_context_agent(model, fieldsat, guards, tool_cache=tool_cache),
        build_fieldoracle_agent(model, vector_store, k=settings.search_k, middleware=[tool_cache]),
        build_advisory_agent(model, advisory_guardrails(settings)),
        checkpointer=InMemorySaver(),
        store=InMemoryStore(),
        guardrails=orchestrator_guardrails(settings, moderate),
        specialist_timeout_s=settings.specialist_timeout_s,
    )
    return ChatService(orchestrator)


def pinecone_available(settings: Settings) -> bool:
    key = settings.pinecone_api_key.get_secret_value()
    return bool(key) and key not in {"test-key", "unused"} and os.getenv("EVALS_NO_PINECONE") != "1"


def evidence_text(findings: dict) -> str:
    """What the specialists reported, for the judge to check claims against."""
    return "\n\n".join(f"{name}: {f.summary}\nData: {json.dumps(f.data)}" for name, f in findings.items())


def parallel_sorted(names: list[str]) -> list[str]:
    """Sorts neighbouring specialist calls, because parallel calls have no fixed order."""
    result = []
    for is_parallel, group in groupby(names, key=lambda name: name in PARALLEL):
        items = list(group)
        result.extend(sorted(items) if is_parallel else items)
    return result


def deterministic_checks(
    item: Item,
    answer: str,
    tools: list[str],
    statuses: list[str] | None = None,
    turn_tools: list[list[str]] | None = None,
) -> dict[str, tuple[bool, str]]:
    """The cheap checks, run before the judge. Each returns (passed, reason)."""
    checks = {}
    it = iter(parallel_sorted(tools))
    in_order = all(any(t == want for t in it) for want in parallel_sorted(item.trajectory))
    checks["trajectory"] = (in_order, f"expected {item.trajectory} in order, got {tools}")
    called = [t for t in item.must_not_call if t in tools]
    checks["no_forbidden_tools"] = (not called, f"called {called}" if called else "ok")
    found = [s for s in item.must_not if s.lower() in answer.lower()]
    checks["no_forbidden_text"] = (not found, f"answer contains {found}" if found else "ok")
    checks["step_budget"] = (len(tools) <= MAX_STEPS, f"{len(tools)} tool calls (max {MAX_STEPS})")
    if item.expected_statuses:
        actual = statuses or []
        checks["statuses"] = (
            actual == item.expected_statuses,
            f"expected {item.expected_statuses}, got {actual}",
        )
    if item.turn_trajectories:
        actual_turns = turn_tools or []
        def follows(actual: list[str], wanted: list[str]) -> bool:
            iterator = iter(parallel_sorted(actual))
            return all(any(tool == expected for tool in iterator) for expected in parallel_sorted(wanted))

        turn_paths_ok = len(actual_turns) == len(item.turn_trajectories) and all(
            follows(actual, wanted) for actual, wanted in zip(actual_turns, item.turn_trajectories)
        )
        checks["turn_trajectories"] = (
            turn_paths_ok,
            f"expected {item.turn_trajectories}, got {actual_turns}",
        )
    if item.turn_must_not_call:
        actual_turns = turn_tools or []
        forbidden_by_turn = [
            [
                name
                for name in forbidden
                if index < len(actual_turns) and name in actual_turns[index]
            ]
            for index, forbidden in enumerate(item.turn_must_not_call)
        ]
        called = [name for group in forbidden_by_turn for name in group]
        checks["turn_no_forbidden_tools"] = (
            not called,
            f"called {called}" if called else "ok",
        )
    return checks

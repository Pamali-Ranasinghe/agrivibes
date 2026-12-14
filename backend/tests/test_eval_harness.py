import asyncio
from types import SimpleNamespace

from evals.harness import Item, deterministic_checks
from evals.run_evals import Runner


def test_golden_can_assert_a_multi_turn_clarification_path():
    item = Item(
        id="case5",
        input="Should I spray?",
        rubric="Clarify before running specialists.",
        trajectory=["ask_clarification", "ask_clarification"],
        expected_statuses=["needs_clarification", "needs_clarification"],
        turn_trajectories=[["ask_clarification"], ["ask_clarification"]],
        turn_must_not_call=[["ask_weather_agent"], ["ask_weather_agent"]],
    )

    checks = deterministic_checks(
        item,
        "Farmer: Should I spray?\nAgriVibe (needs_clarification): Which field?",
        ["ask_clarification", "ask_clarification"],
        statuses=["needs_clarification", "needs_clarification"],
        turn_tools=[["ask_clarification"], ["ask_clarification"]],
    )

    assert all(passed for passed, _reason in checks.values())


def test_golden_detects_specialist_called_during_clarification():
    item = Item(
        id="case5",
        input="Should I spray?",
        rubric="Clarify before running specialists.",
        expected_statuses=["needs_clarification"],
        turn_must_not_call=[["ask_weather_agent"]],
    )

    checks = deterministic_checks(
        item,
        "Which field?",
        ["ask_clarification", "ask_weather_agent"],
        statuses=["needs_clarification"],
        turn_tools=[["ask_clarification", "ask_weather_agent"]],
    )

    assert checks["turn_no_forbidden_tools"][0] is False


def test_eval_runner_can_start_a_new_thread_midway_through_a_trajectory():
    class Service:
        def __init__(self):
            self.calls = []

        async def chat(self, message, user_id, thread_id=None):
            self.calls.append((message, user_id, thread_id))
            return SimpleNamespace(
                message=message,
                answer="ok",
                status="answered",
                thread_id=thread_id or f"thread-{len(self.calls)}",
                tools_called=[],
                findings={},
                guardrails=[],
            )

    service = Service()
    item = Item(
        id="case5-saved-field",
        input="Tell me about my field.",
        followups=["Another question", "A new conversation"],
        new_thread_before=[2],
        rubric="",
    )

    asyncio.run(Runner(service, None, None).answer(item, "run-1"))

    assert [call[2] for call in service.calls] == [None, "thread-1", None]
    assert {call[1] for call in service.calls} == {"eval-case5-saved-field-run-1"}

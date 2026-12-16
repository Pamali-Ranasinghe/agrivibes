from typing import ClassVar

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, hook_config
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.store.base import BaseStore
from langgraph.types import Checkpointer

from agrivibe.agents.orchestrator.memory import AgriVibeState, FarmerContext, remember_the_farm
from agrivibe.agents.orchestrator.prompts import SYSTEM_PROMPT
from agrivibe.agents.orchestrator.tools import ask_clarification, make_specialist_tools, save_requirements
from agrivibe.core.mcp import FieldSat, pick_tools


class ClarificationGate(AgentMiddleware):
    """Prevents a specialist from running in the same model step as a clarification."""

    blocked_tools: ClassVar[set[str]] = {
        "save_requirements",
        "ask_weather_agent",
        "ask_farm_context_agent",
        "ask_knowledge_agent",
        "ask_advisory_agent",
    }

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        """Ends the turn once a question has been asked."""
        for message in reversed(state["messages"]):
            if not isinstance(message, ToolMessage):
                return None
            if message.name == "ask_clarification":
                return {"messages": [AIMessage(message.content)], "jump_to": "end"}
        return None

    async def awrap_tool_call(self, request, handler):
        messages = request.state.get("messages", [])
        current = messages[-1] if messages else None
        is_clarifying = any(
            call["name"] == "ask_clarification"
            for call in getattr(current, "tool_calls", [])
        )
        if is_clarifying and request.tool_call["name"] in self.blocked_tools:
            return ToolMessage(
                content="Skipped: wait for the farmer's clarification before continuing.",
                tool_call_id=request.tool_call["id"],
                name=request.tool_call["name"],
                status="error",
            )
        return await handler(request)


def build_orchestrator(
    model: BaseChatModel,
    fieldsat: FieldSat,
    weather_agent,
    farm_context_agent,
    knowledge_agent,
    advisory_agent,
    checkpointer: Checkpointer = None,
    store: BaseStore | None = None,
    guardrails=(),
    specialist_timeout_s: float = 20,
):
    """Builds the orchestrator: the one agent the farmer talks to.

    It works out what the farmer needs and calls the specialists as tools. Only the
    orchestrator keeps the conversation; every specialist starts fresh on each call.

    Args:
        model: The chat model that decides which specialists to call and writes the reply.
        fieldsat: The FieldSat server's tools and instructions. The orchestrator keeps list_fields,
            to find the farmer's field, and its prompt ends with the server's instructions.
        weather_agent: Built by build_weather_agent.
        farm_context_agent: Built by build_farm_context_agent.
        knowledge_agent: Built by build_fieldoracle_agent, without a checkpointer.
        advisory_agent: Built by build_advisory_agent.
        checkpointer: Saves each thread's state (messages, requirements, findings), so the
            farmer can ask follow-up questions.
        store: Long-term memory shared by every thread. Holds each farmer's saved field.
        guardrails: Middleware that runs before the rest (Lesson 3): moderation, PII redaction, call limits.
        specialist_timeout_s: Maximum time allowed for one specialist run.

    Returns:
        A compiled agent graph. Run it with `ainvoke`, a `thread_id` and a `FarmerContext`.
    """
    tools = [
        *pick_tools(fieldsat.tools, "list_fields"),
        ask_clarification,
        save_requirements,
        *make_specialist_tools(
            weather_agent, farm_context_agent, knowledge_agent, advisory_agent, timeout_s=specialist_timeout_s
        ),
    ]
    return create_agent(
        model,
        tools=tools,
        system_prompt=fieldsat.prompt(SYSTEM_PROMPT),
        middleware=[ClarificationGate(), *guardrails, remember_the_farm],
        state_schema=AgriVibeState,
        context_schema=FarmerContext,
        checkpointer=checkpointer,
        store=store,
        name="orchestrator",
    )

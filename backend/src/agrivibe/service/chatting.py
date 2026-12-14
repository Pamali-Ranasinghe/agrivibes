from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from agrivibe.agents.orchestrator.memory import FarmerContext
from agrivibe.core.guardrails import start_recording
from agrivibe.core.tracing import Observability, run_config
from agrivibe.models.chat import ChatResponse
from agrivibe.service.answering import current_turn


def tools_called(messages: list[BaseMessage]) -> list[str]:
    """Lists the tools the orchestrator called, in order.

    Args:
        messages: The orchestrator's messages for one turn.

    Returns:
        The tool names. A specialist's own tool calls are not here: they stay inside
        the specialist's run.
    """
    skipped = {
        message.tool_call_id
        for message in messages
        if isinstance(message, ToolMessage)
        and message.status == "error"
        and isinstance(message.content, str)
        and message.content.startswith("Skipped: wait for the farmer's clarification")
    }
    return [
        call["name"]
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call.get("id") not in skipped
    ]


class ChatService:
    """Runs the farmer's messages through the orchestrator."""

    def __init__(
        self,
        orchestrator,
        tracer: BaseCallbackHandler | None = None,
        observability: Observability | None = None,
        tags: list[str] | None = None,
    ):
        """Initializes the service.

        Args:
            orchestrator: The agent built by `build_orchestrator`.
            tracer: A callback handler to trace with, or None. Tests pass a recording one.
            observability: Langfuse, one trace per turn with a known id (Lesson 3). Takes precedence over `tracer`.
            tags: Tags for every trace, for example ["guardrails:on"].
        """
        self.orchestrator = orchestrator
        self.tracer = tracer
        self.observability = observability
        self.tags = tags or []

    async def chat(self, message: str, user_id: str, thread_id: str | None = None) -> ChatResponse:
        """Sends one message to the orchestrator and returns its reply.

        Args:
            message: What the farmer wrote.
            user_id: Who wrote it. Keys the farmer's long-term memory.
            thread_id: The conversation to continue. A new one is started when empty.

        Returns:
            The reply, the tools the orchestrator called for it, and the saved requirements
            and findings.
        """
        thread_id = thread_id or str(uuid4())
        trace_id, tracer = None, self.tracer
        if self.observability is not None:
            trace_id, tracer = self.observability.new_trace()
        events = start_recording()  # guardrails and tool errors append here during the run
        config = run_config("chat", thread_id, tracer, user_id, self.tags)
        result = await self.orchestrator.ainvoke(
            # The empty findings clear the last question's evidence (see merge_findings).
            {"messages": [{"role": "user", "content": message}], "findings": {}},
            config,
            context=FarmerContext(user_id=user_id),
        )
        turn_messages = current_turn(result["messages"])
        turn_tools = tools_called(turn_messages)
        needs_clarification = "ask_clarification" in turn_tools
        answer = result["messages"][-1].text
        if not needs_clarification and result.get("clarification_count", 0):
            await self.orchestrator.aupdate_state(config, {"clarification_count": 0})
        if self.observability is not None and trace_id is not None:
            self.observability.record_events(trace_id, events)
        missing = sorted({detail for name, detail in events if name == "specialist_missing"})
        if missing:
            labels = {
                "weather": "weather information",
                "farm_context": "satellite field information",
                "knowledge": "agricultural document information",
                "advisory": "advisory information",
            }
            notices = [f"I couldn't retrieve the {labels.get(name, name.replace('_', ' '))}." for name in missing]
            if not all(notice.casefold() in answer.casefold() for notice in notices):
                answer = f"{answer.rstrip()}\n\n{' '.join(notices)}"
        return ChatResponse(
            message=message,
            user_id=user_id,
            thread_id=thread_id,
            answer=answer,
            status="needs_clarification" if needs_clarification else "answered",
            clarification=answer if needs_clarification else None,
            tools_called=turn_tools,
            requirements=result.get("requirements"),
            findings=result.get("findings") or {},
            missing=missing,
            trace_id=trace_id,
            guardrails=sorted({name for name, _ in events if name != "specialist_missing"}),
        )

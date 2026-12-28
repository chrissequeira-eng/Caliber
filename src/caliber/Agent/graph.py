"""The agent graph.

    START -> agent --- tool calls ---> review -> execute -> agent ...
                  |--- no tool calls -> END
                  |--- step limit ----> limit -> END

agent    calls the model with the tools bound.
review   collects human input FIRST and has no side effects: it pauses (interrupt)
         for ask_user questions and for consequential tool calls. LangGraph re-runs a
         node from its top when it resumes, so nothing that changes data may happen here.
execute  runs the calls (approved ones only, for consequential tools) and logs them.
limit    closes the turn politely when MAX_STEPS model calls have been used.

After a rejection the next model call gets no tools, so the agent can only acknowledge:
no retries, no workarounds.
"""

import json
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from caliber.Agent.approval import summarize_call
from caliber.Agent.state import AgentState
from caliber.Tools.registry import is_consequential

ASK_USER = "ask_user"


def make_ask_user_tool() -> StructuredTool:
    """The graph-level ask_user action. It is shown to the model like any tool but is
    handled by the graph (it pauses for the user), never sent to the tool server."""

    def ask_user(question: str) -> str:
        """Ask the user a question when something is unclear or missing."""
        return question

    return StructuredTool.from_function(func=ask_user, name=ASK_USER)


def _envelope_error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


def build_graph(
    model: Any,
    tools: Sequence[BaseTool],
    system_prompt: str,
    max_steps: int,
    checkpointer: Any = None,
    db_url: str | None = None,
):
    """Build and compile the graph. `model` needs .bind_tools(tools) and .ainvoke(messages)."""
    tools_by_name = {t.name: t for t in tools}
    model_with_tools = model.bind_tools([*tools, make_ask_user_tool()])

    async def agent(state: AgentState) -> dict[str, Any]:
        history = [SystemMessage(content=system_prompt), *state["messages"]]
        active = model if state.get("rejected") else model_with_tools
        reply = await active.ainvoke(history)
        return {"messages": [reply], "step_count": state.get("step_count", 0) + 1}

    def after_agent(state: AgentState) -> str:
        last = state["messages"][-1]
        if not getattr(last, "tool_calls", None):
            return END
        if state.get("step_count", 0) >= max_steps:
            return "limit"
        return "review"

    async def limit(state: AgentState) -> dict[str, Any]:
        unanswered = [
            ToolMessage(
                content=json.dumps(_envelope_error("step_limit", "Not executed: step limit reached.")),
                tool_call_id=call["id"],
                name=call["name"],
            )
            for call in state["messages"][-1].tool_calls
        ]
        closing = AIMessage(content="I could not finish this request within the step limit.")
        return {"messages": [*unanswered, closing]}

    def review(state: AgentState) -> dict[str, Any]:
        decisions: dict[str, dict[str, Any]] = {}
        for call in state["messages"][-1].tool_calls:
            name, args, call_id = call["name"], call["args"], call["id"]
            if name == ASK_USER:
                answer = interrupt(
                    {"type": "question", "tool_call_id": call_id, "question": str(args.get("question", ""))}
                )
                decisions[call_id] = {"answer": str(answer)}
            elif name in tools_by_name and is_consequential(name):
                verdict = interrupt(
                    {
                        "type": "approval",
                        "tool_call_id": call_id,
                        "tool": name,
                        "args": args,
                        "summary": summarize_call(name, args, db_url),
                    }
                )
                verdict = verdict if isinstance(verdict, dict) else {"decision": str(verdict)}
                decisions[call_id] = {
                    "approved": str(verdict.get("decision", "")).lower() == "approve",
                    "note": verdict.get("note"),
                }
        return {"decisions": decisions}

    async def execute(state: AgentState) -> dict[str, Any]:
        decisions = state.get("decisions", {})
        messages: list[ToolMessage] = []
        log: list[dict[str, Any]] = []
        rejected = False

        for call in state["messages"][-1].tool_calls:
            name, args, call_id = call["name"], call["args"], call["id"]
            approved: bool | None = None

            if name == ASK_USER:
                result: Any = {"answer": decisions.get(call_id, {}).get("answer", "")}
                content = result["answer"]
            elif name not in tools_by_name:
                result = _envelope_error("unknown_tool", f"There is no tool named '{name}'.")
                content = json.dumps(result)
            elif is_consequential(name) and not decisions.get(call_id, {}).get("approved"):
                approved, rejected = False, True
                result = _envelope_error("rejected", "The user rejected this action.")
                content = json.dumps(result)
            else:
                approved = True if is_consequential(name) else None
                result = await tools_by_name[name].ainvoke(args)
                content = json.dumps(result)

            messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
            ok = result.get("ok", True) if isinstance(result, dict) else True
            log.append({"tool": name, "args": args, "result": result, "ok": ok, "approved": approved})

        return {"messages": messages, "tool_call_log": log, "decisions": {}, "rejected": rejected}

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent)
    graph.add_node("review", review)
    graph.add_node("execute", execute)
    graph.add_node("limit", limit)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", after_agent, {END: END, "review": "review", "limit": "limit"})
    graph.add_edge("review", "execute")
    graph.add_edge("execute", "agent")
    graph.add_edge("limit", END)
    return graph.compile(checkpointer=checkpointer)

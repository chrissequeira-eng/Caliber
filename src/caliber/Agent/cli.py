"""Chat with the agent in the terminal.

Needs the tool server and Ollama running:
    uv run python -m caliber.Tools.server        (terminal 1)
    uv run python -m caliber.Agent.cli           (terminal 2)

Type a request. Consequential actions stop and ask you to approve. Ctrl+C or an
empty line quits.
"""

from caliber.Agent.runner import AgentRunner, TurnResult,run_async
from typing import Any

from caliber.Agent.runner import AgentRunner, TurnResult


def _show_tool_calls(calls: list[dict[str, Any]]) -> None:
    for call in calls:
        outcome = "ok" if call["ok"] else f"error: {call['result']['error']['code']}"
        print(f"  [tool] {call['tool']}({call['args']}) -> {outcome}")


async def run_turn(runner: AgentRunner, result: TurnResult) -> TurnResult:
    """Keep answering approvals and questions until the agent has a final answer."""
    shown = 0  # a paused turn returns the whole turn's tool calls each time; print only the new ones
    while True:
        _show_tool_calls(result.tool_calls[shown:])
        shown = len(result.tool_calls)
        if result.status == "awaiting_approval":
            print(f"\nApproval needed:\n{result.pending['summary']}")
            answer = input("Approve? [y/N] ").strip().lower()
            result = await runner.decide(result.thread_id, "approve" if answer == "y" else "reject")
        elif result.status == "awaiting_user":
            print(f"\nagent> {result.reply}")
            result = await runner.send(input("you> ").strip(), result.thread_id)
        else:
            return result


async def chat() -> None:
    async with AgentRunner() as runner:
        print(f"model: {runner.run_config.model_name} | thinking: {runner.run_config.thinking_mode}")
        thread_id: str | None = None
        while True:
            try:
                text = input("\nyou> ").strip()
            except (KeyboardInterrupt, EOFError):
                break
            if not text:
                break
            result = await run_turn(runner, await runner.send(text, thread_id))
            thread_id = result.thread_id
            print(f"\nagent> {result.reply}")


def main() -> None:
    run_async(chat())


if __name__ == "__main__":
    main()

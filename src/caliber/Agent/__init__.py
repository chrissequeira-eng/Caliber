"""The Caliber agent: a LangGraph graph that calls the FastMCP tools.

    state.py      what the graph carries between steps
    prompts.py    loads versioned system prompts from Prompts/<version>/
    model.py      builds the local Qwen3 chat model from the run configuration
    mcp_tools.py  bridge from the FastMCP tool server to LangChain tools
    graph.py      the graph: agent -> review (approval / ask_user) -> execute -> agent
    runner.py     AgentRunner: the interface the API and the eval harness use
    cli.py        a terminal chat for trying the agent by hand
"""

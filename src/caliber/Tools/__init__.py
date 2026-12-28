"""The FastMCP tool server and the pieces it is built from.

    registry.py  which tools need human approval (source of truth)
    results.py   the {"ok": ...} result envelope
    clock.py     the frozen "now"
    server.py    the 14 tools; run it with: uv run python -m caliber.Tools.server
"""

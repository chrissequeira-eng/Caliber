"""Shared test helpers."""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager


@contextmanager
def run_tool_server(port: int, db_url: str) -> Generator[None, None, None]:
    """Run the tool server as its own process on `port`, pointed at `db_url`."""
    env = {**os.environ, "DATABASE_URL": db_url, "MCP_PORT": str(port)}
    process = subprocess.Popen(
        [sys.executable, "-m", "caliber.Tools.server"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                if process.poll() is not None:
                    raise RuntimeError("The tool server exited during start-up")
                time.sleep(0.2)
        else:
            raise RuntimeError("The tool server did not start in time")
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

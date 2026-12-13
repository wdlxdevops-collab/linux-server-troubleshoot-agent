import asyncio
import getpass
import os

from mcp.server.mcpserver import MCPServer
import agent  # your existing agent.py

server = MCPServer("lab-troubleshooter")

# stdio has no per-caller identity, so this server cannot authenticate anyone: whoever starts it
# is trusted. What it does instead: validate the symptom, rate-limit, run one investigation at a
# time, and log the calling OS user and process ids to audit.jsonl.
_limiter = agent.RateLimiter(int(os.getenv("MCP_MAX_CALLS_PER_HOUR", "10")))
_one_at_a_time = asyncio.Lock()


@server.tool()
async def troubleshoot(symptom: str) -> str:
    """Investigate a problem on lab-server (read-only) and return a root-cause report."""
    caller = {"user": getpass.getuser(), "pid": os.getpid(), "ppid": os.getppid()}
    try:
        clean = agent.validate_symptom(symptom)
    except ValueError as exc:
        agent.audit({"event": "mcp_call", "caller": caller, "accepted": False, "reason": str(exc)})
        return f"Rejected: {exc}"
    if not _limiter.allow():
        agent.audit({"event": "mcp_call", "caller": caller, "accepted": False, "reason": "rate limit"})
        return "Rejected: rate limit reached. Try again later."
    agent.audit({"event": "mcp_call", "caller": caller, "accepted": True, "symptom": clean})
    async with _one_at_a_time:
        return (await agent.investigate(clean)).report   # the FINAL REPORT text


if __name__ == "__main__":
    server.run()   # talks over stdin/stdout (stdio)

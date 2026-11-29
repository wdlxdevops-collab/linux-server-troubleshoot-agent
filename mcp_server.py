from mcp.server.mcpserver import MCPServer
import agent  # your existing agent.py

server = MCPServer("lab-troubleshooter")

@server.tool()
async def troubleshoot(symptom: str) -> str:
    """Investigate a problem on lab-server (read-only) and return a root-cause report."""
    return (await agent.investigate(symptom)).report   # the FINAL REPORT text

if __name__ == "__main__":
    server.run()   # talks over stdin/stdout (stdio)

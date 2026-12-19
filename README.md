# Linux Server Troubleshoot Agent

A **read-only AI agent** that diagnoses Linux server problems using the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview).
It investigates a server with safe, allow-listed commands, finds the root cause, and suggests a fix for a **human** to apply.

> **v1 scope:** Apache web server issues on an Ubuntu 22.04 server running in Docker.

---

## How it works

```
Symptom ("apache2 is down")
        │
        ▼
 Claude agent ──plans──► Bash tool call, e.g. "docker exec lab-server apachectl -t"
        ▲                         │
        │              PreToolUse hook → safety.py (deny by default)
        │                 allowed? ── no ──► blocked; reason sent back to the agent
        │                         │ yes
        └── reads output ◄── command runs inside the lab container
        │
        ▼
 Report: Symptom · Evidence · Root cause · Fix · Verify   →  reports/*.md
```

The agent **never changes the server**. It only reads, then recommends.

---

## Features

- **Deny-by-default guardrail**: only read-only `docker` commands against `lab-server` are allowed; pipes, redirects, chaining and destructive commands are blocked.
- **Two tools only**: `Bash` and `Skill`; every call is checked by a `PreToolUse` hook, and only the project's own skills are allowed.
- **Cost and loop limits**: per-run budget cap (`max_budget_usd`) and turn limit (`max_turns`).
- **Audit log**: every command (allowed or blocked) is recorded in `audit.jsonl`.
- **Saved reports**: each successful run writes a Markdown report to `reports/`.
- **Skills (runbooks)**: Apache, resource (CPU/RAM/load), network (curl, wget, netstat, ss), Apache performance and log analysis runbooks in `.claude/skills/`, loaded only when relevant.
- **Human-curated memory**: `CLAUDE.md` holds verified known issues and is loaded on every run; auto memory is disabled.
- **Reproducible failure lab**: scripts build a healthy server and inject known faults.
- **MCP server**: `mcp_server.py` exposes the agent as one `troubleshoot` tool.
- **Argument-level guardrail**: `curl`/`wget` may only call `localhost` or `127.0.0.1` (the URL is parsed, not prefix-matched). File-reading commands are limited to `/var/log/apache2`, `/etc/apache2`, `/var/www` and a few exact `/proc` files. Other commands use flag allow-lists.
- **Command timeouts**: allowed `docker exec` commands are wrapped in `timeout 10`, and the Bash tool has its own 20 s limit. The guard fails closed: any error inside the hook means deny.
- **Untrusted-output handling**: the prompt treats logs and config as data, and every report is sanitized (no images, links or risky HTML), gets a warning banner, and lists each Fix and Verify command as *known fix*, *read-only check* or **REVIEW**, with a production note.
- **Unit-tested guardrail**: the tests prove safe commands pass and dangerous ones are blocked.
- **Evals and CI**: `evals/run_evals.py` breaks the lab, runs the agent and scores the root cause and cost. `pytest` runs on every push and the evals run weekly.

---

## Project structure

```
.
├── agent.py            # The agent: model, tool, hooks, limits, audit log, report saving
├── mcp_server.py       # MCP server exposing the troubleshoot tool
├── safety.py           # Command allow-list (the guardrail)
├── CLAUDE.md           # Environment facts + verified incidents, loaded into every run
├── .claude/skills/
│   ├── apache-troubleshooting/SKILL.md
│   ├── resource-troubleshooting/SKILL.md
│   ├── network-troubleshooting/SKILL.md
│   ├── performance-troubleshooting/SKILL.md
│   └── log-analysis/SKILL.md
├── .github/workflows/
│   ├── main.yml        # Regenerates diagram.svg on push to main
│   ├── ci.yml          # pytest on every push and pull request
│   └── evals.yml       # Weekly agent evals against the Docker lab
├── evals/
│   ├── run_evals.py    # Break the lab, run the agent, score the report, record cost
│   └── scenarios.json  # Expected root cause and acceptable first skill per scenario
├── requirements.txt
├── diagram.svg         # Generated codebase visualization
├── LICENSE
├── lab/
│   ├── Dockerfile      # Ubuntu 22.04 + Apache "server"
│   ├── setup_lab.sh    # Build and start a healthy lab-server
│   └── break.sh        # Reset the lab, then inject one of 11 faults
└── tests/
    ├── test_safety.py       # Guardrail, report review and MCP helper tests
    └── test_consistency.py  # CLAUDE.md table, break.sh scenarios, evals and skills stay in sync
```

Generated at runtime (git-ignored): `audit.jsonl`, `reports/`. Eval results go to `evals/results.jsonl`. `.claude/settings.local.json` is personal and git-ignored.

---

## Prerequisites

- Ubuntu 22.04 (or similar Linux)
- Python 3.10+
- Docker, with your user in the `docker` group
- A Claude API key from the [Claude Console](https://console.anthropic.com/) (set a monthly spend limit there)

---

## Setup

```bash
# 1. Clone and enter the project
git clone <your-repo-url> && cd <repo-folder>

# 2. Python environment
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Configuration
nano .env                      # add the line: ANTHROPIC_API_KEY=<your key>
chmod 600 .env                 # agent.py reads .env itself; no need to source it

# 4. Verify the guardrail
pytest -q                      # expect: all tests pass

# 5. Start a healthy lab
chmod +x lab/*.sh
./lab/setup_lab.sh             # expect: lab-server healthy (HTTP 200)
```

The site is published on the host at **http://localhost:8080** (bound to `127.0.0.1` only).

---

## Usage

### 1. Break the lab

```bash
./lab/break.sh bad-config
```

The script prints a **symptom** only. It does not reveal the cause.

### 2. Run the agent with that symptom

```bash
python agent.py "apache2 is down on lab-server and does not come back."
```

### 3. Read the result

- The **FINAL REPORT** is printed at the end of the run.
- It is saved to `reports/report-<timestamp>.md`.
- Every command the agent tried is in `audit.jsonl`:

```bash
python3 -m json.tool --json-lines audit.jsonl
```

### 4. Apply the fix yourself

The agent is read-only. Review the **Fix** section, run the commands, then run the **Verify** commands.
The report ends with a **Command review** table. Run only commands marked *known fix* or *read-only check*, and read anything marked **REVIEW** carefully: the report is built from server logs, which can contain injected text.

### 5. Run the evals (optional, costs API money)

```bash
python evals/run_evals.py              # all 11 scenarios
python evals/run_evals.py high-cpu     # one scenario
```

Each scenario passes only if the **Root cause** section names the expected cause and the first skill loaded is an acceptable one. Results (pass/fail, turns, cost) are appended to `evals/results.jsonl`. This needs Docker and a key, and it **recreates `lab-server`**. CI runs it weekly (`.github/workflows/evals.yml`, repo secret `ANTHROPIC_API_KEY`).

---

## Failure scenarios

| Scenario | Symptom given to the agent | Root cause to find |
|---|---|---|
| `bad-config` | apache2 is down and does not come back | Invalid line in `/etc/apache2/apache2.conf` |
| `permissions` | Website returns an error instead of the home page | `index.html` has mode `000` (HTTP 403) |
| `port-conflict` | apache2 will not start, but something answers on port 80 | Another process (`nc`) holds port 80 |
| `wrong-root` | Website returns "not found" | `DocumentRoot` points to a missing folder (HTTP 404) |
| `high-cpu` | Website is very slow, server overloaded | Busy-loop processes using all CPU |
| `high-memory` | Server running low on memory | One process holding ~300 MB RAM |
| `container-exited` | No response at all from the website | Container killed (exit code 137); Apache must be started after `docker start` |
| `apache-stopped` | Website refuses connections, container is running | Apache process stopped inside a running container |
| `wrong-listen-port` | Apache seems to run, but nothing answers on port 80 | `Listen` in `ports.conf` changed to 8081 |
| `missing-module` | Apache fails to start after a config change | `LoadModule` points to a module file that does not exist |
| `require-denied` | Every page returns Forbidden | `Require all denied` in `apache2.conf` (file modes are fine) |

Every scenario has a row in the `CLAUDE.md` incident table, and a test fails if they drift apart.

`setup_lab.sh` refuses to report healthy unless Apache returns **HTTP 200**, and `break.sh` will not inject a fault into an already-broken lab.

---

## Configuration

Set in `.env` (all optional except the API key):

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | (none) | Claude API key. **Required. Never commit it.** |
| `AGENT_MODEL` | `claude-haiku-5-5` | Model for the agent (e.g. `claude-sonnet-5-5` for a more capable one) |
| `AGENT_MAX_TURNS` | `25` | Maximum agent steps per run |
| `AGENT_MAX_BUDGET_USD` | `0.50` | Hard cost cap per run |
| `MCP_MAX_CALLS_PER_HOUR` | `10` | Rate limit for the MCP `troubleshoot` tool (per server process) |

Override for a single run:

```bash
AGENT_MODEL=claude-sonnet-5-5 python agent.py "..."
```

---

## Memory (`CLAUDE.md`)

`CLAUDE.md` is the agent's long-term knowledge: environment facts and **human-verified** past incidents.
It is loaded at the start of every run (`setting_sources=["project"]`). The agent cannot write to it, and auto memory is disabled.

To add knowledge:

1. Verify the root cause yourself.
2. Add a short entry: symptom → first check → cause seen before → fix.
3. Write general guidance, not fixed answers.
4. Re-run the scenarios to confirm nothing got worse.

Keep it under ~200 lines: it is sent on every run, so every line costs tokens.

---

## Skills (runbooks)

Skills are step-by-step runbooks in `.claude/skills/<name>/SKILL.md`. Unlike `CLAUDE.md`, a skill is loaded **only when the agent needs it**, so detailed checks do not cost tokens on every run.

| Skill | Used for |
|---|---|
| `apache-troubleshooting` | Apache down, config errors, HTTP 403/404/5xx |
| `resource-troubleshooting` | Slow or overloaded server, high CPU, low memory |
| `network-troubleshooting` | curl, wget, netstat, ss; no response, timeouts, port problems |
| `performance-troubleshooting` | Slow under load, MPM and `MaxRequestWorkers` vs memory |
| `log-analysis` | `error.log` and `access.log`, status code counts, timeline |

For a generic "slow" symptom the agent loads `resource-troubleshooting` first and `performance-troubleshooting` only if CPU and memory look healthy. A test checks that every skill description is one line with a "Use ..." boundary; the evals check which skill is picked.

At startup the agent prints `Skills loaded: [...]` and warns if any are missing.
Only reviewed skills listed in `SKILLS` in `agent.py` can load. Never add skills that use `` !`command` `` dynamic context.

---

## Use as an MCP server

This repo exposes one MCP tool: `troubleshoot(symptom)`. It runs the read-only agent
against the local `lab-server` container and returns the root-cause report as text.

Requirements: Docker, the lab running (`./lab/setup_lab.sh`), and your own Claude API key in `.env`.

Register in Claude Code:
```bash
claude mcp add lab-troubleshooter -- /path/to/repo/.venv/bin/python /path/to/repo/mcp_server.py
```

Security: the tool is read-only (deny-by-default guardrail in safety.py). It runs on your
machine only. Do not expose it over a network without authentication.

What the tool does for callers: it trims and validates the symptom (not empty, no control characters, at most 500 characters), rate-limits calls, runs one investigation at a time, and logs each call with the OS user and process ids to `audit.jsonl`. A stdio server cannot tell callers apart, so there is **no real authentication**: whoever can start the server is trusted. The rate limit is in memory and resets when the server restarts.

---

## Security model

| Control | Where |
|---|---|
| Only `Bash` and `Skill` tools are available | `tools=["Bash", "Skill"]` in `agent.py` |
| Only the project's reviewed skills can load | `skills=SKILLS` + hook check |
| Every tool call checked before it runs, deny by default | `PreToolUse` hook → `safety.py` |
| Only read-only commands inside `lab-server` | `safety.py` allow-list |
| Exact-host URL check, path allow-list, flag allow-lists | `safety.py` |
| Guard errors mean deny; only `command` and `timeout` are passed on | `guard_tools` in `agent.py` |
| Hung commands end after 10 s | `add_timeout` in `safety.py` |
| Reports sanitized, bannered and command-reviewed | `review_report` in `agent.py` |
| Symptom validation, MCP rate limit and caller logging | `validate_symptom`, `mcp_server.py` |
| No pipes, redirects, chaining, substitution or globs | `safety.py` |
| Cost and loop limits | `max_budget_usd`, `max_turns` |
| Full audit trail | `audit.jsonl` |
| Human applies every fix | Read-only design |

**Important notes**

- Membership in the `docker` group is equivalent to root on the host. The guardrail is what keeps the agent safe: keep `safety.py` strict and run `pytest` after every change.
- The system prompt is **not** a security control. Enforcement lives in code (the hook).
- Server output (logs, config) is untrusted and may contain prompt-injection text. The allow-list blocks any resulting action, and rule 9 in the prompt tells the model to treat it as data. The allow-list cannot stop injected text from steering the **report**, which is why the Command review table exists. Treat every Fix command as untrusted until you read it.
- Do not run the agent as `root`. Never use `permission_mode="bypassPermissions"`.
- Never commit `.env`. Check `git status` before every push.

---

## Limitations

- Read-only: it diagnoses but does not fix.
- v1 covers Apache scenarios in a Docker lab only.
- It does not learn on its own; it improves only when `CLAUDE.md`, the prompt or the tools are improved.
- Model output can vary between runs; validate with repeated runs.
- `total_cost_usd` is a client-side estimate, not a billing statement.
- The command timeout relies on the SDK applying the hook's rewritten command. Check the `ran` field in `audit.jsonl` on your first run.
- `cat`, `head`, `tail`, `ls` and `grep -r`/`-R` follow symlinks, so a symlink planted under `/var/www` could point outside the allowed folders.
- Command output is not size-capped, so reading a very large log can use up the budget (see the roadmap: `PostToolUse` hook).
- `docker inspect lab-server` shows the container's environment variables, so keep secrets out of them.
- The command review only covers commands in code spans or code blocks, not commands written in plain sentences.
- Eval scoring is keyword based and each scenario runs once, so treat a single failure as a signal to look, not proof.

---

## Roadmap

- [x] `evals/run_evals.py`: run every scenario and score root cause, skill choice, turns and cost (still to do: repeat each scenario and add a healthy-lab control)
- [x] `container-exited` scenario
- [ ] read-only `docker ps -a` / `docker events`
- [ ] `--resume` to continue an earlier investigation
- [ ] `PostToolUse` hook: secret redaction, output truncation, prompt-injection flagging
- [ ] Replace the Bash tool with an argv-based tool that runs without a shell
- [ ] Haiku collector subagent + Sonnet analyst
- [ ] Structured (Pydantic) report output
- [ ] Notifications (Telegram / Slack / email)
- [ ] Fix-with-approval mode (human approves each action)
- [ ] More Linux scenarios: disk full, failed services, DNS

---
![Visualization of the codebase](./diagram.svg)

## License

MIT. See [LICENSE](LICENSE).

"""Command allow-list for the troubleshooting agent.

The agent's Bash tool can run ANY command on your machine. This module is the
guardrail: every command is checked here (via a PreToolUse hook) before it runs.

Design: deny by default. A command is allowed only if it is one of a few
read-only docker commands that target the lab container.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from urllib.parse import urlsplit

from pydantic import BaseModel

CONTAINER = "lab-server"

# Shell features that could chain, redirect, or inject extra commands.
FORBIDDEN_CHARS: tuple[str, ...] = (";", "&", "|", ">", "<", "`", "$", "\n", "\\", "(", ")", "{", "}", "*", "?")

# Read-only commands allowed INSIDE the container (after `docker exec lab-server`).
ALLOWED_INNER: frozenset[str] = frozenset(
    {
        # files, processes, disk
        "cat", "ls", "ps", "df", "du", "stat", "head", "tail", "grep", "find", "id", "whoami", "hostname",
        # CPU / memory / load
        "free", "uptime", "nproc", "vmstat", "top",
        # network
        "ss", "netstat", "curl", "wget",
        # apache
        "apachectl", "apache2ctl",
    }
)

# Per-command arguments that would make a "read-only" command dangerous or hang.
BLOCKED_ARGS: dict[str, frozenset[str]] = {
    "find": frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}),
    "tail": frozenset({"-f", "-F", "--follow"}),
    "curl": frozenset({"-o", "--output", "-O", "--remote-name", "-T", "--upload-file", "-d", "--data", "-X", "--request", "-K", "--config"}),
    "wget": frozenset({"-O", "--output-document", "-o", "--output-file", "-P", "--directory-prefix", "-i", "--input-file",
                       "-r", "--recursive", "-m", "--mirror", "-e", "--execute", "--post-data", "--post-file", "--method"}),
}

# apachectl: config test, vhost/module listing, version only. No start/stop/restart/graceful.
ALLOWED_APACHECTL_ARGS: frozenset[str] = frozenset({"-t", "-S", "-M", "-v", "-V", "configtest"})
# Exact hostnames (compared after URL parsing, never by string prefix).
ALLOWED_HTTP_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1"})

# Files and folders the file-reading commands may touch inside the container.
ALLOWED_PATH_ROOTS: tuple[str, ...] = ("/var/log/apache2", "/etc/apache2", "/var/www")
# Exact /proc files only: never /proc/<pid>/..., which exposes environ, cmdline, fd.
ALLOWED_PROC_FILES: frozenset[str] = frozenset(
    {"/proc/loadavg", "/proc/uptime", "/proc/meminfo", "/proc/cpuinfo", "/proc/stat", "/proc/version"}
)

# Flag allow-lists: (short flags, short flags taking a value, long flags, long flags taking a value).
# Anything not listed is denied. Unknown flags are the usual way a read-only command writes or reads elsewhere.
FLAG_SPECS: dict[str, tuple[str, str, frozenset[str], frozenset[str]]] = {
    "cat": ("nbsEAT", "", frozenset(), frozenset()),
    "head": ("qv", "nc", frozenset(), frozenset({"--lines", "--bytes"})),
    "tail": ("qv", "nc", frozenset(), frozenset({"--lines", "--bytes"})),
    "ls": ("lahtrRdFiSnAs1", "", frozenset(), frozenset()),
    "du": ("ahsckx", "d", frozenset(), frozenset()),
    "stat": ("f", "c", frozenset(), frozenset()),
    # -f/--file (pattern file) and -d/-D are not listed, so they are denied.
    "grep": ("nirRcHhlLsvwxFEIa", "emABC", frozenset(),
             frozenset({"--include", "--exclude", "--exclude-dir"})),
    "curl": ("sSIiv", "m", frozenset({"--silent", "--show-error", "--head", "--include", "--verbose"}),
             frozenset({"--max-time", "--connect-timeout"})),
    "wget": ("qS", "T", frozenset({"--quiet", "--server-response", "--spider"}),
             frozenset({"--timeout", "--tries"})),
    # Commands with no value-taking or state-changing options: ss -K/-F, free -s/-c, hostname <name> are all denied.
    "ss": ("ltunpaesmi46Hn", "", frozenset(), frozenset()),
    "free": ("bkmgthwl", "", frozenset(), frozenset()),
    "uptime": ("ps", "", frozenset(), frozenset()),
    "df": ("hkTiPla", "", frozenset(), frozenset()),
    "hostname": ("", "", frozenset(), frozenset()),
    "id": ("", "", frozenset(), frozenset()),
    "whoami": ("", "", frozenset(), frozenset()),
}
SIMPLE_COMMANDS: frozenset[str] = frozenset({"ss", "free", "uptime", "df", "hostname", "id", "whoami"})
PATH_COMMANDS: frozenset[str] = frozenset({"cat", "head", "tail", "ls", "du", "stat", "grep", "find"})
FIND_FLAGS: frozenset[str] = frozenset({"-print", "-ls", "-empty"})
FIND_VALUE_FLAGS: frozenset[str] = frozenset(
    {"-name", "-iname", "-type", "-mtime", "-mmin", "-maxdepth", "-mindepth", "-size", "-perm", "-user", "-group"}
)
# ps options whose next argument is a value, not a BSD option string.
PS_VALUE_FLAGS: frozenset[str] = frozenset({"-C", "-o", "-p", "-u", "-U", "-t", "-G", "-g", "-s", "--sort"})

# top must run once in batch mode, otherwise it is interactive and never exits.
ALLOWED_TOP_ARGS: frozenset[str] = frozenset({
    "-b -n 1", "-bn1", "-b -n1", "-bn 1",
    "-b -n 1 -o %CPU", "-bn1 -o %CPU", "-b -n 1 -o %MEM", "-bn1 -o %MEM",
})
# netstat flags only (no -c: continuous mode never exits).
NETSTAT_FLAG_CHARS: frozenset[str] = frozenset("tulnpaseirW")
VMSTAT_MAX_INTERVAL, VMSTAT_MAX_COUNT = 2, 5


def _is_local_url(url: str) -> bool:
    """True only if the URL really points at localhost / 127.0.0.1 over plain http."""
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        return False
    return (
        parts.scheme == "http"
        and parts.hostname in ALLOWED_HTTP_HOSTS
        and parts.username is None
        and parts.password is None
    )


def _path_ok(path: str) -> bool:
    """True if the path is inside an allowed folder or is an allowed /proc file."""
    if not path.startswith("/") or "\0" in path or ".." in path.split("/"):
        return False
    norm = posixpath.normpath(path)
    if norm.startswith("//"):  # normpath keeps a leading double slash
        norm = "/" + norm.lstrip("/")
    if norm in ALLOWED_PROC_FILES:
        return True
    return any(norm == root or norm.startswith(root + "/") for root in ALLOWED_PATH_ROOTS)


def _parse_flags(cmd: str, rest: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """Split args into positionals and (flag, value) pairs. Raises ValueError on any unlisted flag."""
    short, short_val, long_flags, long_val = FLAG_SPECS[cmd]
    positional: list[str] = []
    values: list[tuple[str, str]] = []
    it = iter(rest)
    for arg in it:
        if arg.startswith("--"):
            name, eq, val = arg.partition("=")
            if name in long_flags and not eq:
                continue
            if name in long_val:
                if not eq:
                    val = next(it, "")
                values.append((name, val))
                continue
            raise ValueError(f"Option '{arg}' is not allowed for '{cmd}'.")
        if arg.startswith("-") and len(arg) > 1:
            if cmd in {"head", "tail"} and re.fullmatch(r"-\d+", arg):
                continue
            for i, ch in enumerate(arg[1:], start=1):
                if ch in short:
                    continue
                if ch in short_val:
                    values.append((f"-{ch}", arg[i + 1:] or next(it, "")))
                    break
                raise ValueError(f"Option '-{ch}' is not allowed for '{cmd}'.")
            continue
        positional.append(arg)
    return positional, values


def _check_paths(cmd: str, rest: list[str]) -> Decision | None:
    """Return a deny Decision, or None if the arguments are acceptable."""
    try:
        if cmd == "find":
            return _check_find(rest)
        positional, values = _parse_flags(cmd, rest)
    except ValueError as exc:
        return _deny(str(exc))

    if cmd in {"head", "tail"} and any(not re.fullmatch(r"[+-]?\d+", v) for _, v in values):
        return _deny(f"'{cmd}' -n/-c needs a number.")
    if cmd in {"du", "grep"} and any(f in {"-d", "-m", "-A", "-B", "-C"} and not v.isdigit() for f, v in values):
        return _deny(f"Numeric option value expected for '{cmd}'.")

    paths = positional
    if cmd == "grep" and not any(f == "-e" for f, _ in values):
        paths = positional[1:]  # first positional is the pattern
    if not paths:
        return _deny(f"'{cmd}' needs an explicit file or folder path.")
    bad = [p for p in paths if not _path_ok(p)]
    if bad:
        return _deny(
            f"Path {bad[0]!r} is outside the allowed locations {list(ALLOWED_PATH_ROOTS)} "
            f"and {sorted(ALLOWED_PROC_FILES)}."
        )
    return None


def _check_simple(cmd: str, rest: list[str]) -> Decision | None:
    """ss, free, uptime, df, hostname, id, whoami: allow-listed flags; positionals only for df (a safe path)."""
    try:
        positional, _ = _parse_flags(cmd, rest)
    except ValueError as exc:
        return _deny(str(exc))
    if positional and not (cmd == "df" and all(p == "/" or _path_ok(p) for p in positional)):
        return _deny(f"'{cmd}' takes no positional arguments here.")
    return None


def _check_find(rest: list[str]) -> Decision | None:
    i = 0
    while i < len(rest) and not rest[i].startswith("-"):
        i += 1
    start, expr = rest[:i], rest[i:]
    if not start:
        return _deny("'find' needs an explicit start path.")
    if any(not _path_ok(p) for p in start):
        return _deny(f"'find' start path must be inside {list(ALLOWED_PATH_ROOTS)}.")
    j = 0
    while j < len(expr):
        flag = expr[j]
        if flag in FIND_FLAGS:
            j += 1
        elif flag in FIND_VALUE_FLAGS and j + 1 < len(expr):
            j += 2
        elif flag == "-newer" and j + 1 < len(expr) and _path_ok(expr[j + 1]):
            j += 2
        else:
            return _deny(f"'find' expression '{flag}' is not allowed.")
    return None


def _check_ps(rest: list[str]) -> Decision | None:
    """Deny BSD 'e' (prints every process's environment, like reading /proc/<pid>/environ)."""
    prev = ""
    for arg in rest:
        if not arg.startswith("-") and prev not in PS_VALUE_FLAGS and "e" in arg:
            return _deny("ps 'e' prints process environments and is not allowed.")
        prev = arg
    return None


def _check_http_flags(cmd: str, rest: list[str]) -> Decision | None:
    urls = [a for a in rest if "://" in a]
    others = [a for a in rest if "://" not in a]
    try:
        extra, values = _parse_flags(cmd, others)
    except ValueError as exc:
        return _deny(str(exc))
    if any(not v.isdigit() for v in extra) or any(not v.isdigit() for _, v in values):
        return _deny(f"Only numeric option values (e.g. timeouts) are allowed for {cmd}.")
    if len(urls) != 1 or not _is_local_url(urls[0]):
        return _deny(f"{cmd} may only call exactly one http://localhost or http://127.0.0.1 URL inside the container.")
    return None


class Decision(BaseModel):
    allowed: bool
    reason: str


def _deny(reason: str) -> Decision:
    return Decision(allowed=False, reason=reason)


def _check_inner(args: list[str]) -> Decision:
    """Check the command that will run inside the container."""
    if not args:
        return _deny("No command given after the container name.")

    cmd, rest = args[0], args[1:]
    if cmd not in ALLOWED_INNER:
        return _deny(f"'{cmd}' is not in the read-only allow-list: {sorted(ALLOWED_INNER)}.")

    blocked = BLOCKED_ARGS.get(cmd, frozenset())
    for arg in rest:
        if arg in blocked or any(arg.startswith(b + "=") for b in blocked if b.startswith("--")):
            return _deny(f"Argument '{arg}' is not allowed for '{cmd}'.")
        # Attached short-option values such as "-O/tmp/x" or "-ofile".
        if cmd == "wget" and any(arg.startswith(b) and len(arg) > len(b) for b in blocked if not b.startswith("--")):
            return _deny(f"Argument '{arg}' is not allowed for 'wget'.")

    if cmd == "top" and " ".join(rest) not in ALLOWED_TOP_ARGS:
        return _deny("Use 'top -b -n 1' (optionally '-o %CPU' or '-o %MEM'); interactive top never exits.")

    if cmd == "netstat":
        if not rest or any(not a.startswith("-") or a.startswith("--") or not set(a[1:]) <= NETSTAT_FLAG_CHARS for a in rest):
            return _deny("Use netstat with short flags only, e.g. 'netstat -tulnp', 'netstat -an', 'netstat -s'.")

    if cmd == "vmstat":
        if len(rest) > 2 or any(not a.isdigit() for a in rest):
            return _deny("Use 'vmstat' or 'vmstat <interval> <count>', e.g. 'vmstat 1 5'.")
        if len(rest) >= 1 and int(rest[0]) > VMSTAT_MAX_INTERVAL:
            return _deny(f"vmstat interval must be {VMSTAT_MAX_INTERVAL} seconds or less.")
        if len(rest) == 2 and int(rest[1]) > VMSTAT_MAX_COUNT:
            return _deny(f"vmstat count must be {VMSTAT_MAX_COUNT} or less.")

    if cmd == "nproc" and rest:
        return _deny("Use 'nproc' without arguments.")

    if cmd in {"apachectl", "apache2ctl"} and (not rest or any(a not in ALLOWED_APACHECTL_ARGS for a in rest)):
        return _deny(
            f"Only '{cmd} -t', '-S', '-M', '-v', '-V' or 'configtest' are allowed "
            "(no start, stop, restart or graceful)."
        )

    if cmd in {"curl", "wget"}:
        denied = _check_http_flags(cmd, rest)
        if denied:
            return denied
        if cmd == "wget" and "--spider" not in rest:
            return _deny("wget must use --spider (check only, never download). Example: 'wget -q -S --spider http://localhost'.")

    if cmd in PATH_COMMANDS:
        denied = _check_paths(cmd, rest)
        if denied:
            return denied

    if cmd in SIMPLE_COMMANDS:
        denied = _check_simple(cmd, rest)
        if denied:
            return denied

    if cmd == "ps":
        denied = _check_ps(rest)
        if denied:
            return denied

    return Decision(allowed=True, reason="Read-only command inside lab container.")


# Fix commands a human may run after a report. Exact match only (whitespace-normalised).
# Everything else in a report's Fix section is marked REVIEW; it is never removed.
FIX_ALLOWLIST: frozenset[str] = frozenset(
    {
        "docker start lab-server",
        "docker exec lab-server apachectl -k start",
        "docker exec lab-server apachectl -k restart",
        "docker exec lab-server apachectl -k graceful",
        "docker exec lab-server apachectl -t",
        "docker exec lab-server apachectl configtest",
    }
)


def classify_fix(command: str) -> Decision:
    """allowed=True if the command is a known, reviewed fix; otherwise a human must review it."""
    norm = " ".join(command.split())
    if norm in FIX_ALLOWLIST:
        return Decision(allowed=True, reason="Known fix from the reviewed list.")
    return Decision(allowed=False, reason="Not in the known-fix list: review before running.")


# Whether each known fix is also right outside this lab. Unknown commands: always review.
PRODUCTION_NOTES: dict[str, str] = {
    "docker start lab-server": "Lab only: assumes Apache runs in a Docker container; use the service manager instead.",
    "docker exec lab-server apachectl -k start": "Lab only as written; on a host run `systemctl start apache2` and check `apachectl -t` first.",
    "docker exec lab-server apachectl -k restart": "Drops in-flight requests; prefer graceful on production.",
    "docker exec lab-server apachectl -k graceful": "Safe on production if `apachectl -t` passes first.",
    "docker exec lab-server apachectl -t": "Safe: read-only.",
    "docker exec lab-server apachectl configtest": "Safe: read-only.",
}


def production_note(command: str) -> str:
    return PRODUCTION_NOTES.get(" ".join(command.split()), "Unknown: check it by hand.")


COMMAND_TIMEOUT_S = 10
_EXEC_PREFIX = f"docker exec {CONTAINER} "


def add_timeout(command: str) -> str:
    """Wrap an already-allowed 'docker exec lab-server <cmd>' in `timeout`, so a hung find or vmstat ends.

    Call only after check_command allowed the command. Other docker commands are returned unchanged
    (the Bash tool's own timeout covers them).
    """
    if command.startswith(_EXEC_PREFIX):
        return f"{_EXEC_PREFIX}timeout -k 2 {COMMAND_TIMEOUT_S} {command[len(_EXEC_PREFIX):]}"
    return command


def _logs_flags_ok(flags: list[str]) -> bool:
    """docker logs: only `--tail N` / `--tail=N` and `-t`/`--timestamps`. Anything else (-f, -tf, --follow=true) is denied."""
    i = 0
    while i < len(flags):
        f = flags[i]
        if f in {"-t", "--timestamps"}:
            i += 1
        elif f == "--tail" and i + 1 < len(flags) and flags[i + 1].isdigit():
            i += 2
        elif f.startswith("--tail=") and f[7:].isdigit():
            i += 1
        else:
            return False
    return True


def check_command(command: str) -> Decision:
    """Return whether the agent may run this shell command."""
    if not command.strip():
        return _deny("Empty command.")

    for ch in FORBIDDEN_CHARS:
        if ch in command:
            return _deny(
                f"Character {ch!r} is not allowed (no pipes, redirects, chaining, globs or substitution). "
                "Run one simple command at a time."
            )

    try:
        argv = shlex.split(command)
    except ValueError as exc:
        return _deny(f"Could not parse command: {exc}")

    if argv[0] != "docker" or len(argv) < 2:
        return _deny(f"Only docker commands against '{CONTAINER}' are allowed.")

    sub = argv[1]

    if sub == "ps" and len(argv) == 2:
        return Decision(allowed=True, reason="List containers.")

    if sub in {"logs", "inspect"}:
        target = argv[-1]
        flags = argv[2:-1]
        if target != CONTAINER:
            return _deny(f"'docker {sub}' is only allowed for '{CONTAINER}'.")
        if sub == "logs" and not _logs_flags_ok(flags):
            return _deny("Use only 'docker logs [--tail N] [-t] lab-server'; following logs would hang.")
        if sub == "inspect" and flags:
            return _deny("Use 'docker inspect lab-server' without extra flags.")
        return Decision(allowed=True, reason=f"Read-only 'docker {sub}'.")

    if sub == "stats":
        if argv[2:] == ["--no-stream", CONTAINER]:
            return Decision(allowed=True, reason="One-shot container CPU/memory usage.")
        return _deny(f"Use exactly 'docker stats --no-stream {CONTAINER}' (without --no-stream it never exits).")

    if sub == "exec":
        # Strict form: docker exec lab-server <cmd> ... (no -it, -u, -e, -w or other flags).
        if len(argv) < 3 or argv[2] != CONTAINER:
            return _deny(f"Use exactly 'docker exec {CONTAINER} <command>' with no extra docker flags.")
        return _check_inner(argv[3:])

    return _deny(f"'docker {sub}' is not allowed. Allowed: ps, logs, inspect, stats, exec (read-only).")

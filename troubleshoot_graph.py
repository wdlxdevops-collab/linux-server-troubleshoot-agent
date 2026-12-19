"""
troubleshoot_graph.py
Knowledge graph for a Linux server troubleshooting agent.

Each node is a problem. Edges:
  causes     -> likely root causes (other nodes or plain-text causes)
  affects    -> other problems this one can trigger (cascade)
Each node also has symptoms (what the user sees), diagnose commands
(read-only checks) and fix commands (may change the system).
"""

GRAPH = {
    # ---------------- Resources ----------------
    "high_cpu": {
        "description": "CPU is overloaded",
        "symptoms": ["slow server", "high load", "cpu 100%", "server is slow", "lagging"],
        "causes": ["runaway_process", "high_memory", "bad config"],
        "affects": ["nginx_down", "mysql_down"],
        "diagnose": ["top -bn1 | head -15", "uptime", "ps aux --sort=-%cpu | head"],
        "fix": ["kill <PID>", "systemctl restart <service>"],
    },
    "high_memory": {
        "description": "RAM is almost full or OOM killer is active",
        "symptoms": ["out of memory", "oom killed", "high memory usage", "swap full", "cannot allocate memory"],
        "causes": ["memory leak", "too many processes", "no swap configured"],
        "affects": ["high_cpu", "mysql_down", "nginx_down"],
        "diagnose": ["free -h", "ps aux --sort=-%mem | head", "dmesg | grep -i 'out of memory'"],
        "fix": ["systemctl restart <service>", "kill <PID>", "add swap space"],
    },
    "disk_full": {
        "description": "A filesystem has no free space",
        "symptoms": ["no space left on device", "disk full", "disk usage 100%", "cannot write file"],
        "causes": ["large_logs", "cache buildup", "old backups", "temp files"],
        "affects": ["nginx_down", "mysql_down", "service_failed_to_start"],
        "diagnose": ["df -h", "du -sh /var/* | sort -h | tail", "df -i"],
        "fix": ["journalctl --vacuum-size=200M", "apt clean", "logrotate -f /etc/logrotate.conf"],
    },
    "inode_full": {
        "description": "No free inodes even though disk space is free",
        "symptoms": ["no space left on device but df shows free", "inodes full", "cannot create file"],
        "causes": ["millions of small files", "mail or session files piling up"],
        "affects": ["disk_full"],
        "diagnose": ["df -i", "find /var -xdev -type f | cut -d/ -f1-3 | sort | uniq -c | sort -n | tail"],
        "fix": ["delete the directory with many small files after reviewing it"],
    },
    "large_logs": {
        "description": "Log files are growing without rotation",
        "symptoms": ["huge log file", "var log is large", "logs filling disk"],
        "causes": ["logrotate not configured", "debug mode on", "app error loop"],
        "affects": ["disk_full"],
        "diagnose": ["ls -lhS /var/log | head", "du -sh /var/log", "cat /etc/logrotate.conf"],
        "fix": ["logrotate -f /etc/logrotate.conf", "truncate -s 0 /var/log/<file>.log"],
    },

    # ---------------- Services ----------------
    "service_failed_to_start": {
        "description": "A systemd service will not start",
        "symptoms": ["service failed to start", "failed to start", "unit entered failed state", "job for service failed"],
        "causes": ["config error", "port_in_use", "permission_denied", "disk_full"],
        "affects": [],
        "diagnose": ["systemctl status <service>", "journalctl -xeu <service> --no-pager | tail -30"],
        "fix": ["fix the error shown in the journal", "systemctl restart <service>"],
    },
    "nginx_down": {
        "description": "Nginx is not serving requests",
        "symptoms": ["nginx down", "502 bad gateway", "website not loading", "port 80 not responding", "nginx not running"],
        "causes": ["port_in_use", "config error", "disk_full", "high_memory"],
        "affects": [],
        "diagnose": ["systemctl status nginx", "nginx -t", "tail -n 30 /var/log/nginx/error.log", "ss -tulpn | grep :80"],
        "fix": ["nginx -t && systemctl restart nginx"],
    },
    "mysql_down": {
        "description": "MySQL / MariaDB is not accepting connections",
        "symptoms": ["mysql down", "cannot connect to database", "can't connect to mysql server", "database connection refused"],
        "causes": ["high_memory", "disk_full", "config error", "corrupted tables"],
        "affects": [],
        "diagnose": ["systemctl status mysql", "tail -n 30 /var/log/mysql/error.log", "df -h /var/lib/mysql"],
        "fix": ["systemctl restart mysql"],
    },

    # ---------------- Ports and network ----------------
    "port_in_use": {
        "description": "Another process already holds the port",
        "symptoms": ["address already in use", "port already in use", "bind failed", "port conflict", "eaddrinuse"],
        "causes": ["old process still running", "two services configured on same port"],
        "affects": ["service_failed_to_start", "nginx_down"],
        "diagnose": ["ss -tulpn | grep :<port>", "lsof -i :<port>"],
        "fix": ["kill <PID>", "change the port in the service config", "systemctl restart <service>"],
    },
    "firewall_blocking": {
        "description": "Firewall rules block the traffic",
        "symptoms": ["connection timed out", "port closed from outside", "works locally but not remotely", "firewall blocking"],
        "causes": ["ufw or iptables rule missing", "cloud security group closed"],
        "affects": ["ssh_timeout", "nginx_down"],
        "diagnose": ["ufw status verbose", "iptables -L -n | head -30", "ss -tulpn"],
        "fix": ["ufw allow <port>/tcp", "open the port in the cloud security group"],
    },
    "dns_failure": {
        "description": "Hostnames do not resolve",
        "symptoms": ["temporary failure in name resolution", "could not resolve host", "dns not working", "ping works by ip but not by name"],
        "causes": ["bad /etc/resolv.conf", "dns server down", "systemd-resolved stopped"],
        "affects": [],
        "diagnose": ["cat /etc/resolv.conf", "resolvectl status", "dig google.com", "ping -c2 8.8.8.8"],
        "fix": ["systemctl restart systemd-resolved", "set a working nameserver, e.g. 1.1.1.1"],
    },
    "network_unreachable": {
        "description": "The server has no network path out",
        "symptoms": ["network is unreachable", "no internet", "cannot ping", "no route to host"],
        "causes": ["interface down", "missing default gateway", "provider outage"],
        "affects": ["dns_failure"],
        "diagnose": ["ip a", "ip route", "ping -c2 <gateway>"],
        "fix": ["ip link set <iface> up", "systemctl restart networking", "check provider status"],
    },

    # ---------------- SSH ----------------
    "ssh_connection_refused": {
        "description": "Nothing is listening on the SSH port",
        "symptoms": ["ssh connection refused", "connection refused port 22", "cannot ssh"],
        "causes": ["sshd not running", "sshd on a different port", "port_in_use"],
        "affects": [],
        "diagnose": ["systemctl status sshd", "ss -tlnp | grep ssh", "grep -i '^Port' /etc/ssh/sshd_config"],
        "fix": ["systemctl start sshd", "sshd -t && systemctl restart sshd"],
    },
    "ssh_timeout": {
        "description": "SSH connection hangs and times out",
        "symptoms": ["ssh timed out", "ssh connection timed out", "ssh hangs", "ssh no response"],
        "causes": ["firewall_blocking", "network_unreachable", "wrong ip address"],
        "affects": [],
        "diagnose": ["ping -c3 <host>", "nc -zv <host> 22", "ufw status"],
        "fix": ["ufw allow 22/tcp", "open port 22 in the cloud security group"],
    },
    "ssh_permission_denied": {
        "description": "SSH reaches the server but login is rejected",
        "symptoms": ["permission denied (publickey)", "ssh permission denied", "ssh authentication failed", "too many authentication failures"],
        "causes": ["wrong key", "bad permissions on ~/.ssh", "user not allowed", "password login disabled"],
        "affects": [],
        "diagnose": ["ssh -vvv user@host", "ls -ld ~/.ssh ~/.ssh/authorized_keys", "grep -E 'PubkeyAuthentication|PasswordAuthentication|AllowUsers' /etc/ssh/sshd_config", "tail -n 30 /var/log/auth.log"],
        "fix": ["chmod 700 ~/.ssh", "chmod 600 ~/.ssh/authorized_keys", "chown -R $USER:$USER ~/.ssh"],
    },
    "ssh_host_key_changed": {
        "description": "Client warns the remote host identification changed",
        "symptoms": ["remote host identification has changed", "host key verification failed", "possible dns spoofing"],
        "causes": ["server was rebuilt", "new server on the same ip", "possible man-in-the-middle"],
        "affects": [],
        "diagnose": ["ssh-keygen -F <host>", "confirm the change is expected with the server owner"],
        "fix": ["ssh-keygen -R <host>  (only after confirming the change is expected)"],
    },

    # ---------------- Permissions ----------------
    "permission_denied": {
        "description": "A user or service cannot access a file or directory",
        "symptoms": ["permission denied", "operation not permitted", "access denied", "cannot open file", "403 forbidden"],
        "causes": ["wrong owner", "wrong mode bits", "selinux or apparmor", "service runs as another user"],
        "affects": ["service_failed_to_start"],
        "diagnose": ["ls -l <path>", "namei -l <path>", "id <user>", "aa-status"],
        "fix": ["chown <user>:<group> <path>", "chmod 644 <file>  (or 755 for directories)"],
    },
    "sudo_not_allowed": {
        "description": "User cannot use sudo",
        "symptoms": ["is not in the sudoers file", "sudo permission denied", "user is not allowed to run sudo"],
        "causes": ["user not in sudo group", "bad sudoers entry"],
        "affects": [],
        "diagnose": ["groups <user>", "sudo -l -U <user>"],
        "fix": ["usermod -aG sudo <user>  (run as root)", "visudo to fix the sudoers file"],
    },
}


# ---------------------------------------------------------------
# Query functions
# ---------------------------------------------------------------

_STOPWORDS = {"the", "a", "an", "is", "my", "to", "on", "in", "of", "not", "and", "or", "it", "i", "can", "cant", "cannot"}


def _words(text):
    cleaned = "".join(c.lower() if c.isalnum() or c.isspace() else " " for c in text)
    return {w for w in cleaned.split() if w not in _STOPWORDS}


def diagnose_problem(symptom, top=3):
    """Match free text to the best problems. Returns a list of (problem, score)."""
    user_words = _words(symptom)
    scored = []
    for name, node in GRAPH.items():
        best = (0.0, 0)  # (score, number of words matched) - longer phrase wins ties
        for phrase in node["symptoms"]:
            phrase_words = _words(phrase)
            if not phrase_words:
                continue
            if phrase.lower() in symptom.lower():
                cand = (1.0, len(phrase_words))
            else:
                matched = len(user_words & phrase_words)
                cand = (matched / len(phrase_words), matched)
            best = max(best, cand)
        if best[0] >= 0.5:
            scored.append((name, round(best[0], 2), best[1]))
    scored.sort(key=lambda x: (x[1], x[2]), reverse=True)
    return [(n, s) for n, s, _ in scored[:top]]


def find_root_causes(problem):
    """Causes of a problem. Causes that are graph nodes can be followed further."""
    return GRAPH.get(problem, {}).get("causes", [])


def get_diagnostic_commands(problem):
    return GRAPH.get(problem, {}).get("diagnose", [])


def get_fix_commands(problem):
    return GRAPH.get(problem, {}).get("fix", [])


def find_impact(problem):
    """Everything that can break because of this problem (follows 'affects' edges)."""
    seen, queue = [], list(GRAPH.get(problem, {}).get("affects", []))
    while queue:
        node = queue.pop(0)
        if node in seen:
            continue
        seen.append(node)
        queue.extend(GRAPH.get(node, {}).get("affects", []))
    return seen


def find_graph_causes(problem):
    """Causes that are themselves problems in the graph (worth checking first)."""
    return [c for c in find_root_causes(problem) if c in GRAPH]


def get_solution(symptom):
    """One call for the agent: returns a dict, or None if nothing matches."""
    matches = diagnose_problem(symptom)
    if not matches:
        return None
    problem, score = matches[0]
    return {
        "problem": problem,
        "confidence": score,
        "description": GRAPH[problem]["description"],
        "causes": find_root_causes(problem),
        "check_first": find_graph_causes(problem),
        "diagnose": get_diagnostic_commands(problem),
        "fix": get_fix_commands(problem),
        "may_also_break": find_impact(problem),
        "other_matches": [m[0] for m in matches[1:]],
    }


if __name__ == "__main__":
    import json
    import sys

    text = " ".join(sys.argv[1:]) or "ssh permission denied (publickey)"
    print(json.dumps(get_solution(text), indent=2))

---
name: performance-troubleshooting
description: Runbook for Apache capacity problems on lab-server, comparing MPM and MaxRequestWorkers with memory per worker. Use only once CPU and memory look healthy (see resource-troubleshooting), or when the symptom names load, queued or timed-out requests, or Apache workers.
---

# Apache performance (capacity) runbook

All commands are read-only and run against the `lab-server` container. One command per call.
The container is limited to **1 CPU** and **512 MiB RAM**.

## Step 1: Which MPM is running?
- `docker exec lab-server apachectl -V`: read the `Server MPM:` line (`prefork`, `worker` or `event`).
- `docker exec lab-server apachectl -M`: the loaded `mpm_..._module`.

Do not assume prefork. The MPM decides the formula in step 5.

## Step 2: What are the limits?
- `docker exec lab-server grep -R -n -e MaxRequestWorkers -e ServerLimit -e ThreadsPerChild /etc/apache2/mods-enabled /etc/apache2/apache2.conf /etc/apache2/conf-enabled`
- Use `-R`, not `-r`: the files in `*-enabled` are symlinks, and `-r` skips them.
- Ignore comment lines (`#`) and settings for an MPM that is not loaded.
- `apachectl -V` does not show MaxRequestWorkers.

## Step 3: Memory per Apache process
- `docker exec lab-server ps -C apache2 -o pid,ppid,user,rss,cmd --sort=-rss`
- `RSS` is in KB. Average the child processes (`www-data`); leave out the root parent. Count the children.

## Step 4: Memory budget
- `docker stats --no-stream lab-server`: usage against the 512 MiB limit.
- Do not use `free` or /proc/meminfo for the budget: inside a container they report the host's memory.

## Step 5: Compare
| MPM | Maximum child processes |
|---|---|
| prefork | MaxRequestWorkers (one process per request) |
| worker, event | MaxRequestWorkers / ThreadsPerChild |

- Worst case = maximum child processes x average child RSS.
- Available to Apache = 512 MiB minus memory used by everything else.
- RSS counts shared pages in every process, so the worst case is an upper estimate.
  Idle workers can also be much smaller than busy ones. State both in the report.

## Step 6: Did it really happen?
- `docker exec lab-server grep -n -e AH00161 -e AH00484 -e AH10159 /var/log/apache2/error.log`
  - `AH00161`: prefork reached MaxRequestWorkers.
  - `AH00484`: worker/event reached MaxRequestWorkers.
  - `AH10159`: worker/event is close to the limit.
- `docker exec lab-server grep -n -i -e fork -e "Cannot allocate memory" -e "exit signal" /var/log/apache2/error.log`
- `docker inspect lab-server`: `OOMKilled` in State.

## Step 7: Decide

| Evidence | Conclusion |
|---|---|
| Worst case is above available memory, and memory is near the limit or processes are killed or cannot fork | Limit too high for the RAM (prefork is the usual case) |
| Limit-reached message, while memory and CPU have room | Limit too low: requests queue |
| Worst case is above available memory, but no sign it happened | A risk, not the proven root cause. Say so |
| Limits fit and were never reached | Not a capacity problem: check resource-troubleshooting and log-analysis |

## Fix guidance (for the human; never run these yourself)
- Limit too high: set MaxRequestWorkers to at most (available memory / average child RSS), times
  ThreadsPerChild for worker/event, with some headroom. Edit the loaded MPM's file in
  /etc/apache2/mods-available/, then `apachectl -t` and `apachectl -k graceful`.
- Limit too low: raise it only if the worst case still fits in memory. Raise ServerLimit too if needed.
- Large prefork workers (e.g. mod_php): consider the event MPM with PHP-FPM, or more RAM.

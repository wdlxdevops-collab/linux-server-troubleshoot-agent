#!/usr/bin/env bash
# Reset the lab, then break it on purpose. Usage: ./lab/break.sh <scenario>
# Prints the symptom to give the agent. The root cause is NOT printed - the agent must find it.
set -euo pipefail

NAME="lab-server"
DIR="$(cd "$(dirname "$0")" && pwd)"
SCENARIO="${1:-}"

run() { docker exec "$NAME" bash -c "$1"; }

# Start from a healthy baseline. If setup fails, stop: never break an already-broken lab.
reset() {
  "$DIR/setup_lab.sh" >/dev/null \
    || { echo "Baseline lab is NOT healthy - scenario '$SCENARIO' was NOT applied." >&2; exit 1; }
}

case "$SCENARIO" in
  bad-config)
    reset
    run "apachectl -k stop; sleep 1; echo 'this is not valid apache config' >> /etc/apache2/apache2.conf"
    SYMPTOM="apache2 is down on lab-server and does not come back."
    ;;
  permissions)
    reset
    run "chmod 000 /var/www/html/index.html"
    SYMPTOM="The website on lab-server returns an error instead of the home page."
    ;;
  port-conflict)
    reset
    run "apachectl -k stop; sleep 1"
    docker exec -d "$NAME" nc -lk 80
    sleep 1
    run "apachectl -k start 2>/dev/null || true"
    SYMPTOM="apache2 on lab-server will not start, but something answers on port 80."
    ;;
  wrong-root)
    reset
    run "sed -i 's#DocumentRoot /var/www/html#DocumentRoot /var/www/site#' /etc/apache2/sites-enabled/000-default.conf && apachectl -k graceful 2>/dev/null"
    SYMPTOM="The website on lab-server returns 'not found' for the home page."
    ;;
  high-cpu)
    reset
    # Two busy loops; the container is capped at 1 CPU, so it shows ~100% CPU without hurting the host.
    docker exec -d "$NAME" sh -c 'while :; do :; done'
    docker exec -d "$NAME" sh -c 'while :; do :; done'
    SYMPTOM="The website on lab-server is very slow and the server feels overloaded."
    ;;
  high-memory)
    reset
    # Holds ~300 MB of RAM in a shell variable; the container is capped at 512 MB.
    docker exec -d "$NAME" sh -c 'cache=$(head -c 300M /dev/zero | tr "\0" a); sleep infinity'
    sleep 5
    SYMPTOM="lab-server is running low on memory and the website may become unstable."
    ;;
  container-exited)
    reset
    # SIGKILL: the container exits with code 137 and Apache is gone with it.
    docker kill "$NAME" >/dev/null
    SYMPTOM="There is no response at all from the website on lab-server."
    ;;
  apache-stopped)
    reset
    # The container keeps running; only Apache is stopped.
    run "apachectl -k stop; sleep 1"
    SYMPTOM="The website on lab-server refuses connections, but the container itself is running."
    ;;
  wrong-listen-port)
    reset
    run "sed -i 's/^Listen 80\$/Listen 8081/' /etc/apache2/ports.conf && apachectl -k graceful"
    sleep 1
    SYMPTOM="Apache seems to be running on lab-server, but nothing answers on port 80."
    ;;
  missing-module)
    reset
    run "apachectl -k stop; sleep 1; echo 'LoadModule ghost_module /usr/lib/apache2/modules/mod_ghost.so' >> /etc/apache2/apache2.conf"
    SYMPTOM="apache2 on lab-server fails to start after someone changed the configuration."
    ;;
  require-denied)
    reset
    run "sed -i 's/Require all granted/Require all denied/' /etc/apache2/apache2.conf && apachectl -k graceful"
    sleep 1
    SYMPTOM="Every page on the lab-server website returns Forbidden."
    ;;
  *)
    echo "Usage: $0 {bad-config|permissions|port-conflict|wrong-root|high-cpu|high-memory|container-exited|apache-stopped|wrong-listen-port|missing-module|require-denied}" >&2
    exit 1
    ;;
esac

echo "Scenario '$SCENARIO' is ready."
echo "Give the agent this symptom:"
echo "  $SYMPTOM"

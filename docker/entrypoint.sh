#!/usr/bin/env bash
# Starts redis-server and ipa-indexer side by side. If either one exits, the other is
# stopped and the container exits, so the orchestrator can restart it.
#
#   docker run IMAGE                    redis + indexer
#   docker run IMAGE --maxmemory 256mb  same, with extra redis-server options
#   docker run IMAGE <command> ...      run <command> instead (e.g. ipa-indexer status)
set -Eeuo pipefail

if [[ $# -gt 0 && "${1#-}" == "$1" ]]; then
    exec "$@"
fi

if [[ -n "${REDIS_PASSWORD_FILE:-}" ]]; then
    REDIS_PASSWORD="$(<"$REDIS_PASSWORD_FILE")"
fi

# The password goes in a config file rather than on the command line, where any
# process could read it.
conf=/run/ipa/redis.conf
(umask 077 && : >"$conf")
if [[ -n "${REDIS_PASSWORD:-}" ]]; then
    if [[ "$REDIS_PASSWORD" == *$'\n'* ]]; then
        echo "REDIS_PASSWORD must not contain newlines" >&2
        exit 2
    fi
    escaped="${REDIS_PASSWORD//\\/\\\\}"
    escaped="${escaped//\"/\\\"}"
    printf 'requirepass "%s"\n' "$escaped" >>"$conf"
else
    echo "WARNING: REDIS_PASSWORD is not set, Redis accepts unauthenticated clients" >&2
fi

as_redis=()
if [[ "$(id -u)" == 0 ]]; then
    chown redis:redis "$conf"
    as_redis=(setpriv --reuid redis --regid redis --clear-groups)
fi

stopping=
stop() {
    stopping=1
    kill -TERM "$redis_pid" "$indexer_pid" 2>/dev/null || true
}
trap stop TERM INT

# docker-entrypoint.sh (from the redis image) drops privileges and loads the bundled
# modules, including the Query Engine.
docker-entrypoint.sh redis-server "$conf" "$@" &
redis_pid=$!
"${as_redis[@]}" ipa-indexer run &
indexer_pid=$!

set +e
wait -n "$redis_pid" "$indexer_pid"
status=$?
[[ -n "$stopping" ]] || echo "a process exited unexpectedly (status $status), stopping" >&2
stop
wait "$redis_pid"
redis_status=$?
wait "$indexer_pid"

if [[ -n "$stopping" && "$status" -ge 128 ]]; then
    exit "$redis_status"
fi
exit $((status == 0 ? 1 : status))

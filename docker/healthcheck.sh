#!/usr/bin/env bash
# Healthy when Redis answers and IPAIndex exists.
set -euo pipefail

if [[ -n "${REDIS_PASSWORD_FILE:-}" ]]; then
    REDIS_PASSWORD="$(<"$REDIS_PASSWORD_FILE")"
fi
if [[ -n "${REDIS_PASSWORD:-}" ]]; then
    export REDISCLI_AUTH="$REDIS_PASSWORD"
fi

reply="$(redis-cli FT.INFO "${IPA_INDEX_NAME:-IPAIndex}" 2>&1)"
[[ "$reply" != *ERR* && "$reply" != *NOAUTH* && "$reply" == *index_name* ]]

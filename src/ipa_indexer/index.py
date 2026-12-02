"""Creating IPAIndex and synchronising its documents without ever emptying it."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Iterable

import redis
from redis.commands.search.field import TagField, TextField
from redis.commands.search.index_definition import IndexDefinition, IndexType

log = logging.getLogger(__name__)

LANGUAGE = "italian"

SCHEMA = (
    TextField("ipa_code", weight=2.0),
    TextField("name", weight=2.0, sortable=True),
    TextField("site"),
    TextField("pec"),
    TextField("city", weight=1.4),
    TextField("county"),
    TextField("region"),
    TagField("type"),
    TextField("rtd_name"),
    TextField("rtd_pec"),
    TextField("rtd_mail"),
)

# Bookkeeping lives in plain strings: the index has no key prefix, so every hash
# in the database is indexed and must be an IndicePA document.
SCHEMA_KEY = "ipa-indexer:schema"
LAST_RUN_KEY = "ipa-indexer:last_run"
LOCK_KEY = "ipa-indexer:lock"

BATCH_SIZE = 500


def schema_fingerprint() -> str:
    definition = {"language": LANGUAGE, "fields": [list(map(str, f.args)) for f in SCHEMA]}
    return hashlib.sha256(json.dumps(definition).encode()).hexdigest()


def index_exists(r: redis.Redis, name: str) -> bool:
    try:
        r.ft(name).info()
        return True
    except redis.ResponseError:
        return False


def ensure_index(r: redis.Redis, name: str) -> None:
    """Creates the index, or recreates it (keeping the documents) if the schema changed."""
    fingerprint = schema_fingerprint()
    exists = index_exists(r, name)
    if exists and r.get(SCHEMA_KEY) == fingerprint:
        return
    if exists:
        log.info("index=%s schema changed, recreating it (documents are kept)", name)
        r.ft(name).dropindex(delete_documents=False)
    r.ft(name).create_index(
        SCHEMA, definition=IndexDefinition(index_type=IndexType.HASH, language=LANGUAGE)
    )
    r.set(SCHEMA_KEY, fingerprint)
    log.info("index=%s created", name)
    wait_until_indexed(r, name)


def wait_until_indexed(r: redis.Redis, name: str, timeout: float = 600) -> None:
    deadline = time.monotonic() + timeout
    while str(r.ft(name).info().get("indexing", "0")) not in ("0", "0.0"):
        if time.monotonic() > deadline:
            raise TimeoutError(f"index {name} still indexing after {timeout}s")
        time.sleep(0.5)


def indexed_keys(r: redis.Redis, name: str) -> set[str]:
    keys: set[str] = set()
    response, cursor = r.execute_command(
        "FT.AGGREGATE", name, "*", "LOAD", "1", "@__key", "WITHCURSOR", "COUNT", "5000"
    )
    while True:
        for row in response[1:]:
            fields = dict(zip(row[::2], row[1::2], strict=True))
            keys.add(fields["__key"])
        if not cursor:
            return keys
        response, cursor = r.execute_command("FT.CURSOR", "READ", name, cursor)


def _batches(items: list, size: int) -> Iterable[list]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def sync_documents(
    r: redis.Redis, name: str, documents: dict[str, dict[str, str]]
) -> tuple[int, int]:
    """Writes every document and removes the ones no longer in IndicePA.

    Each batch is a MULTI/EXEC, so readers always see a whole document, either the
    old or the new version; the index is never dropped or emptied.
    """
    stale = sorted(indexed_keys(r, name) - documents.keys())

    for batch in _batches(sorted(documents.items()), BATCH_SIZE):
        pipe = r.pipeline(transaction=True)
        for key, document in batch:
            pipe.delete(key)
            pipe.hset(key, mapping=document)
        pipe.execute()

    for batch in _batches(stale, BATCH_SIZE):
        r.unlink(*batch)

    return len(documents), len(stale)


def record_run(r: redis.Redis, **fields: object) -> None:
    r.set(LAST_RUN_KEY, json.dumps(fields, default=str))


def last_run(r: redis.Redis) -> dict | None:
    value = r.get(LAST_RUN_KEY)
    return json.loads(value) if value else None

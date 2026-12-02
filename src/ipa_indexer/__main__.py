"""ipa-indexer command line.

ipa-indexer run      refresh at start (optional) and then every day at IPA_REFRESH_TIME
ipa-indexer sync     refresh once and exit (non-zero on failure)
ipa-indexer status   print the outcome of the last refresh
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import signal
import sys
import threading
import time
from datetime import datetime, timedelta
from datetime import time as clock_time
from zoneinfo import ZoneInfo

import redis

from . import index, records, sources
from .config import ConfigError, Settings

log = logging.getLogger("ipa_indexer")


def connect(settings: Settings) -> redis.Redis:
    return redis.Redis.from_url(
        settings.redis_url,
        password=settings.redis_password,
        decode_responses=True,
        socket_timeout=60,
        health_check_interval=30,
    )


def wait_for_redis(r: redis.Redis, stop: threading.Event, timeout: float | None = None) -> bool:
    deadline = None if timeout is None else time.monotonic() + timeout
    while not stop.is_set():
        try:
            if r.ping():
                return True
        except redis.AuthenticationError:
            raise
        except (redis.ConnectionError, redis.TimeoutError, redis.BusyLoadingError):
            pass
        if deadline is not None and time.monotonic() > deadline:
            return False
        stop.wait(1)
    return False


def refresh(settings: Settings, r: redis.Redis) -> bool:
    """One full refresh. Returns False if another refresh holds the lock."""
    lock = r.lock(index.LOCK_KEY, timeout=600)
    if not lock.acquire(blocking=False):
        log.warning("another refresh is running, skipping")
        return False
    started = time.monotonic()
    try:
        amm_url = settings.amm_url or sources.resolve_url(
            "amministrazioni", settings.ckan_api, settings.http_timeout
        )
        ou_url = settings.ou_url or sources.resolve_url(
            "ou", settings.ckan_api, settings.http_timeout
        )
        amm_rows = sources.parse_tsv(
            sources.download(amm_url, settings.http_timeout), "amministrazioni.txt"
        )
        ou_rows = sources.parse_tsv(sources.download(ou_url, settings.http_timeout), "ou.txt")
        documents = records.build_documents(amm_rows, ou_rows)

        if len(documents) < settings.min_records:
            raise RuntimeError(
                f"only {len(documents)} administrations parsed (IPA_MIN_RECORDS="
                f"{settings.min_records}); keeping the current index"
            )

        index.ensure_index(r, settings.index_name)
        written, removed = index.sync_documents(r, settings.index_name, documents)
        seconds = round(time.monotonic() - started, 1)
        index.record_run(
            r,
            status="ok",
            finished_at=datetime.now(settings.timezone),
            documents=written,
            removed=removed,
            seconds=seconds,
        )
        log.info(
            "index=%s refreshed documents=%d removed=%d seconds=%s",
            settings.index_name,
            written,
            removed,
            seconds,
        )
        return True
    except Exception as exc:
        with contextlib.suppress(redis.RedisError):
            index.record_run(
                r, status="error", finished_at=datetime.now(settings.timezone), error=str(exc)
            )
        raise
    finally:
        with contextlib.suppress(redis.exceptions.LockError):
            lock.release()


def next_run(now: datetime, at: clock_time, tz: ZoneInfo) -> datetime:
    local_now = now.astimezone(tz)
    candidate = datetime.combine(local_now.date(), at, tzinfo=tz)
    if candidate <= local_now:
        candidate = datetime.combine(local_now.date() + timedelta(days=1), at, tzinfo=tz)
    return candidate


def safe_refresh(settings: Settings, r: redis.Redis) -> None:
    try:
        refresh(settings, r)
    except Exception:
        log.exception("refresh failed; the previous index is still being served")


def cmd_run(settings: Settings, stop: threading.Event) -> int:
    r = connect(settings)
    log.info("waiting for Redis at %s", settings.redis_url)
    if not wait_for_redis(r, stop):
        return 0
    # A lock left by a refresh interrupted at shutdown survives in the RDB snapshot;
    # nothing else can be refreshing while the container is starting.
    r.delete(index.LOCK_KEY)
    if settings.run_on_start:
        safe_refresh(settings, r)
    while not stop.is_set():
        when = next_run(datetime.now(settings.timezone), settings.refresh_time, settings.timezone)
        log.info("next refresh at %s", when.isoformat())
        if stop.wait((when - datetime.now(settings.timezone)).total_seconds()):
            break
        safe_refresh(settings, r)
    log.info("stopping")
    return 0


def cmd_sync(settings: Settings, stop: threading.Event) -> int:
    r = connect(settings)
    if not wait_for_redis(r, stop, timeout=60):
        log.error("Redis not reachable at %s", settings.redis_url)
        return 1
    try:
        return 0 if refresh(settings, r) else 1
    except Exception:
        log.exception("refresh failed")
        return 1


def cmd_status(settings: Settings, stop: threading.Event) -> int:
    run = index.last_run(connect(settings))
    print(json.dumps(run, indent=2) if run else "no refresh recorded yet")
    return 0 if run and run.get("status") == "ok" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ipa-indexer",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", nargs="?", default="run", choices=["run", "sync", "status"])
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stdout,
        format="%(asctime)s ipa-indexer %(levelname)s %(message)s",
    )
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    commands = {"run": cmd_run, "sync": cmd_sync, "status": cmd_status}
    return commands[args.command](settings, stop)


if __name__ == "__main__":
    sys.exit(main())

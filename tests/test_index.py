from dataclasses import replace
from datetime import time
from zoneinfo import ZoneInfo

import pytest
import redis
from redis.commands.search.query import Query

from ipa_indexer import index
from ipa_indexer.__main__ import refresh
from ipa_indexer.config import Settings

from .conftest import FIXTURES

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(redis_url):
    return Settings(
        redis_url=redis_url,
        redis_password=None,
        index_name="IPAIndex",
        refresh_time=time(6, 0),
        timezone=ZoneInfo("Europe/Rome"),
        run_on_start=True,
        ckan_api="http://ckan.invalid",
        amm_url=(FIXTURES / "amministrazioni.txt").as_uri(),
        ou_url=(FIXTURES / "ou.txt").as_uri(),
        min_records=1,
        http_timeout=5,
    )


@pytest.fixture
def r(settings):
    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


def test_refresh_builds_a_searchable_index(settings, r):
    assert refresh(settings, r)

    ft = r.ft("IPAIndex")
    assert int(ft.info()["num_docs"]) == 3
    assert r.hgetall("c_x001")["rtd_pec"] == "rtd@pec.comune.prova.it"

    assert [d.id for d in ft.search("Prova").docs] == ["c_x001"]
    assert [d.id for d in ft.search("@pec:legalmail").docs] == ["c_x002"]
    schools = ft.search("@type:{Istituti di Istruzione Statale di Ogni Ordine e Grado}")
    assert [d.id for d in schools.docs] == ["x_scuola"]
    by_name = ft.search(Query("*").sort_by("name"))
    assert [d.id for d in by_name.docs] == ["c_x002", "c_x001", "x_scuola"]

    assert index.last_run(r)["status"] == "ok"


def test_refresh_removes_ceased_administrations_and_stale_fields(settings, r):
    refresh(settings, r)
    r.hset("c_old", mapping={"ipa_code": "c_old", "name": "Ente cessato"})
    r.hset("c_x002", "rtd_name", "Stale Name")
    r.set("unrelated", "kept")

    assert refresh(settings, r)

    assert not r.exists("c_old")
    assert "rtd_name" not in r.hgetall("c_x002")
    assert r.get("unrelated") == "kept"
    assert index.last_run(r)["removed"] == 1


def test_schema_change_recreates_index_without_losing_documents(settings, r):
    refresh(settings, r)
    r.set(index.SCHEMA_KEY, "outdated")

    index.ensure_index(r, "IPAIndex")

    assert r.get(index.SCHEMA_KEY) == index.schema_fingerprint()
    assert int(r.ft("IPAIndex").info()["num_docs"]) == 3


def test_suspicious_download_keeps_current_index(settings, r):
    refresh(settings, r)

    with pytest.raises(RuntimeError, match="IPA_MIN_RECORDS"):
        refresh(replace(settings, min_records=1000), r)

    assert int(r.ft("IPAIndex").info()["num_docs"]) == 3
    assert index.last_run(r)["status"] == "error"


def test_concurrent_refresh_is_skipped(settings, r):
    lock = r.lock(index.LOCK_KEY, timeout=60)
    assert lock.acquire(blocking=False)
    try:
        assert refresh(settings, r) is False
    finally:
        lock.release()

import os
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
REDIS_IMAGE = "redis:8.6"


@pytest.fixture
def fixture_text():
    def read(name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8-sig")

    return read


@pytest.fixture(scope="session")
def redis_container():
    containers = pytest.importorskip("testcontainers.redis")
    try:
        container = containers.RedisContainer(REDIS_IMAGE)
        container.start()
    except Exception as exc:  # Docker not available
        if os.environ.get("REQUIRE_DOCKER"):
            raise
        pytest.skip(f"cannot start {REDIS_IMAGE}: {exc}")
    yield container
    container.stop()


@pytest.fixture
def redis_url(redis_container):
    host = redis_container.get_container_host_ip()
    port = redis_container.get_exposed_port(6379)
    url = f"redis://{host}:{port}/0"
    import redis

    redis.Redis.from_url(url).flushall()
    return url

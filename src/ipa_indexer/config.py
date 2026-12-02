from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo


class ConfigError(ValueError):
    pass


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _bool(name: str, default: bool) -> bool:
    value = _env(name)
    if value is None:
        return default
    if value.lower() in ("1", "true", "yes", "on"):
        return True
    if value.lower() in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} must be a boolean, got {value!r}")


def _int(name: str, default: int) -> int:
    value = _env(name)
    try:
        return int(value) if value is not None else default
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {value!r}") from exc


def _password() -> str | None:
    password_file = _env("REDIS_PASSWORD_FILE")
    if password_file:
        return Path(password_file).read_text().strip() or None
    return _env("REDIS_PASSWORD")


def _refresh_time(value: str) -> time:
    try:
        hours, minutes = value.split(":")
        return time(int(hours), int(minutes))
    except ValueError as exc:
        raise ConfigError(f"IPA_REFRESH_TIME must be HH:MM, got {value!r}") from exc


@dataclass(frozen=True)
class Settings:
    redis_url: str
    redis_password: str | None
    index_name: str
    refresh_time: time
    timezone: ZoneInfo
    run_on_start: bool
    ckan_api: str
    amm_url: str | None
    ou_url: str | None
    min_records: int
    http_timeout: int

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            redis_url=_env("REDIS_URL", "redis://127.0.0.1:6379/0"),
            redis_password=_password(),
            index_name=_env("IPA_INDEX_NAME", "IPAIndex"),
            refresh_time=_refresh_time(_env("IPA_REFRESH_TIME", "06:00")),
            timezone=ZoneInfo(_env("TZ", "Europe/Rome")),
            run_on_start=_bool("IPA_RUN_ON_START", True),
            ckan_api=_env("IPA_CKAN_API", "https://www.indicepa.gov.it/ipa-dati/api/3/action"),
            amm_url=_env("IPA_AMM_URL"),
            ou_url=_env("IPA_OU_URL"),
            min_records=_int("IPA_MIN_RECORDS", 10000),
            http_timeout=_int("IPA_HTTP_TIMEOUT", 120),
        )

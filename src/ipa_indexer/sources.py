"""Locating, downloading and parsing the IndicePA open data files."""

from __future__ import annotations

import csv
import io
import json
import logging
import time
import urllib.parse
import urllib.request
from collections.abc import Iterator

log = logging.getLogger(__name__)

USER_AGENT = "ipa-indexer/2 (+https://github.com/pdavide/ipa-redisearch)"

# dataset id on the IndicePA CKAN portal -> (resource file name, fallback URL)
DATASETS = {
    "amministrazioni": (
        "amministrazioni.txt",
        "https://www.indicepa.gov.it/ipa-dati/dataset/502ff370-1b2c-4310-94c7-f39ceb7500e3"
        "/resource/3ed63523-ff9c-41f6-a6fe-980f3d9e501f/download/amministrazioni.txt",
    ),
    "ou": (
        "ou.txt",
        "https://www.indicepa.gov.it/ipa-dati/dataset/7a2db7d8-4123-41b4-a1d6-d7b712a193f1"
        "/resource/4740588c-eb09-4ce8-92b0-86626508ad49/download/ou.txt",
    ),
}


def _get(url: str, timeout: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def resolve_url(dataset: str, ckan_api: str, timeout: int) -> str:
    """Asks the CKAN API for the current download URL, falling back to the known one."""
    file_name, fallback = DATASETS[dataset]
    url = f"{ckan_api.rstrip('/')}/package_show?{urllib.parse.urlencode({'id': dataset})}"
    try:
        package = json.loads(_get(url, timeout))["result"]
        for resource in package["resources"]:
            if resource.get("name") == file_name or resource.get("url", "").endswith(file_name):
                return resource["url"]
        log.warning("dataset=%s: %s not listed by CKAN, using fallback", dataset, file_name)
    except Exception as exc:  # noqa: BLE001 - any failure means "use the fallback"
        log.warning("dataset=%s: CKAN lookup failed (%s), using fallback", dataset, exc)
    return fallback


def download(url: str, timeout: int, attempts: int = 3) -> str:
    for attempt in range(1, attempts + 1):
        try:
            started = time.monotonic()
            body = _get(url, timeout)
            log.info(
                "downloaded url=%s bytes=%d seconds=%.1f",
                url,
                len(body),
                time.monotonic() - started,
            )
            return body.decode("utf-8-sig")
        except Exception as exc:
            if attempt == attempts:
                raise
            wait = 10 * attempt
            log.warning(
                "download failed url=%s attempt=%d error=%s; retrying in %ds",
                url,
                attempt,
                exc,
                wait,
            )
            time.sleep(wait)
    raise AssertionError("unreachable")


def parse_tsv(text: str, name: str) -> Iterator[dict[str, str]]:
    """Yields one dict per row. Quotes are literal in IndicePA files, so quoting is disabled."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t", quoting=csv.QUOTE_NONE)
    header = [column.strip() for column in next(reader)]
    skipped = 0
    for line_number, row in enumerate(reader, start=2):
        if not row:
            continue
        if len(row) != len(header):
            skipped += 1
            log.warning(
                "%s line %d: expected %d fields, got %d; skipped",
                name,
                line_number,
                len(header),
                len(row),
            )
            continue
        yield dict(zip(header, row, strict=True))
    if skipped:
        log.warning("%s: %d malformed lines skipped", name, skipped)

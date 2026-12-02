# IPA RediSearch

A Redis 8 container image that exposes a full-text index of
[IndicePA](https://www.indicepa.gov.it/), the register of Italian Public
Administrations, and keeps it up to date by itself.

- Based on the official [`redis`](https://hub.docker.com/_/redis) 8 image, which
  bundles the Redis Query Engine (RediSearch).
- A small Python service (`ipa-indexer`) downloads the open data from IndicePA when the
  container starts and every day at 06:00 (Europe/Rome). It then updates the index in place.
  The index is never dropped or emptied, so searches keep working while it is refreshed.

## Run

```sh
docker run -d -p 6379:6379 -e REDIS_PASSWORD=change-me -v ipa-data:/data ghcr.io/pdavide/ipa-redisearch:2
```

Extra arguments are passed to `redis-server`, e.g. `... ipa-redisearch:2 --maxmemory 512mb`.

### Configuration

| Variable | Default | Description |
|---|---|---|
| `REDIS_PASSWORD` | _(none)_ | Password required by Redis (`requirepass`). Any character except newlines. |
| `REDIS_PASSWORD_FILE` | _(none)_ | Read the password from this file (e.g. a Docker/Kubernetes secret). |
| `TZ` | `Europe/Rome` | Time zone used for the daily refresh and the logs. |
| `IPA_REFRESH_TIME` | `06:00` | Daily refresh time, `HH:MM`. |
| `IPA_RUN_ON_START` | `true` | Refresh as soon as the container starts. |
| `IPA_MIN_RECORDS` | `10000` | A download with fewer administrations is treated as broken and the current index is kept. |
| `IPA_AMM_URL`, `IPA_OU_URL` | _(resolved)_ | Override the URLs of `amministrazioni.txt` and `ou.txt`. By default they are looked up through the IndicePA CKAN API, with the known URLs as fallback. |
| `IPA_HTTP_TIMEOUT` | `120` | Download timeout in seconds. |

Data is persisted in `/data` (RDB snapshots), so after a restart the previous index is served
straight away while the new data is downloaded.

### Operations

```sh
docker exec <container> ipa-indexer sync     # refresh now (exit code 1 on failure)
docker exec <container> ipa-indexer status   # outcome of the last refresh, as JSON
```

The image has a `HEALTHCHECK` that passes when Redis answers and `IPAIndex` exists. If
either Redis or the indexer stops, the container exits so it can be restarted.

## Usage

The index is `IPAIndex` (language: Italian). Every administration is a hash whose key is
its IPA code (`cod_amm`, e.g. `c_h501`), with these fields:

| Field | Type | Weight | Source |
|---|---|---|---|
| `ipa_code` | TEXT | 2.0 | `cod_amm` |
| `name` | TEXT, sortable | 2.0 | `des_amm` |
| `site` | TEXT | | `sito_istituzionale` |
| `pec` | TEXT | | first PEC among `mail1`…`mail5` |
| `city` | TEXT | 1.4 | `Comune` |
| `county` | TEXT | | `Provincia` |
| `region` | TEXT | | `Regione` |
| `type` | TAG | | `tipologia_istat` |
| `rtd_name` | TEXT | | Digital transition manager (from `ou.txt`, office `Ufficio_Transizione_Digitale`) |
| `rtd_pec` | TEXT | | first PEC of that office |
| `rtd_mail` | TEXT | | `mail_resp` of that office |

Values are trimmed and runs of whitespace inside them are collapsed to a single space.
Fields with no value in IndicePA (empty, `null`, `da_indicare`) are left out of the hash.

```sh
redis-cli FT.SEARCH IPAIndex '@city:roma @name:capitale' RETURN 2 name pec
redis-cli FT.SEARCH IPAIndex '@type:{Comuni e loro Consorzi e Associazioni}' LIMIT 0 10
```

See the [Redis Query Engine documentation](https://redis.io/docs/latest/develop/ai/search-and-query/).

The index has no key prefix: every hash in the database is indexed, so use this Redis
only for IndicePA. The indexer keeps its own state in string keys under `ipa-indexer:`.

## Upgrading from 1.x

- The image is now built on the official `redis` image instead of `bitnami/redis`. Bitnami
  environment variables (`ALLOW_EMPTY_PASSWORD`, `REDIS_REPLICATION_MODE`, ...) are not
  supported. Use `REDIS_PASSWORD` or `REDIS_PASSWORD_FILE` and pass other settings as
  `redis-server` arguments. The data directory is `/data`.
- The index name, keys, field names and types are unchanged.
- `pec` and `rtd_pec` are now filled in: 1.x looked for `pec` while IndicePA writes `Pec`,
  so these fields were always empty.
- Placeholder values (`null`, `da_indicare`) are no longer indexed.
- Administrations no longer in IndicePA are removed at each refresh. RTD data is attached
  only to administrations that exist in `amministrazioni.txt`.

## Development

Requires [uv](https://docs.astral.sh/uv/) and Docker.

```sh
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest                     # integration tests start a redis:8 container
docker build -t ipa-redisearch:dev .
```

With Colima, set `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock` for the
integration tests.

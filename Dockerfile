# syntax=docker/dockerfile:1

# Redis 8 ships the Query Engine (RediSearch) in the official image: no module to build or copy.
FROM redis:8.6.8 AS base
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/*

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON=/usr/bin/python3 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/ipa-indexer
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM base
LABEL org.opencontainers.image.title="ipa-redisearch" \
      org.opencontainers.image.description="Redis 8 with an auto-updating full-text index of IndicePA" \
      org.opencontainers.image.source="https://github.com/pdavide/ipa-redisearch"
ENV TZ=Europe/Rome \
    PATH=/opt/ipa-indexer/bin:$PATH \
    PYTHONUNBUFFERED=1
COPY --from=build /opt/ipa-indexer /opt/ipa-indexer
COPY --chmod=755 docker/entrypoint.sh docker/healthcheck.sh /usr/local/bin/
RUN install -d -o redis -g redis -m 700 /run/ipa
EXPOSE 6379
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s CMD ["healthcheck.sh"]
ENTRYPOINT ["entrypoint.sh"]
CMD []

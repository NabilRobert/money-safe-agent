# One image for every service: the API, the worker, the fake bank and the migration job.
# Base images are pinned by digest; the tag beside each is for reading.

# The approval screen (web/), built here so the image needs no Node at run time. The API
# serves web/dist at / (app/api/screen.py).
FROM node:24.15.0-alpine@sha256:d1b3b4da11eefd5941e7f0b9cf17783fc99d9c6fc34884a665f40a06dbdfc94f AS screen
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
# The public demo's accounts, listed on the sign-in page (src/lib/demoAccounts.ts). Empty
# outside the demo. On the demo the passwords are meant to be public: they end up in the
# page's JavaScript.
ARG DEMO_ACCOUNTS=""
RUN VITE_DEMO_ACCOUNTS="$DEMO_ACCOUNTS" npm run build

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

COPY --from=ghcr.io/astral-sh/uv:0.13.1@sha256:4a1f3666816dafadd20ceb71eac9a7d56d7ef30279f7d64048519ab901ada336 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH

# Tesseract reads scanned invoices before any model call (D21); Debian's package brings
# the English data, which is all the reading rules use.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN useradd --uid 1000 --create-home app
# Dependencies first, so a code-only change reuses this layer.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-default-groups --no-install-project
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY fakebank ./fakebank
COPY --from=screen /web/dist ./web/dist
RUN uv sync --locked --no-default-groups
USER app

# syntax=docker/dockerfile:1
# camoufox-rest: the Camoufox REST API and its web page.
#
#   docker build -t camoufox-rest .
#   docker run --rm --shm-size=1g -p 127.0.0.1:8000:8000 -e CAMOUFOX_REST_TOKEN \
#     camoufox-rest --trusted-authority 127.0.0.1:8000
#
# The service binds 0.0.0.0 inside the container, so it refuses to start
# without CAMOUFOX_REST_TOKEN. Jobs have public-only, DNS-pinned TCP egress
# unless the operator explicitly passes --allow-private-networks.
#
# Layers run from least to most often changed, so an edit to the service
# rebuilds only the last layer, not the browser download.
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/home/camoufox/venv \
    UV_PYTHON=/usr/local/bin/python3 \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_CACHE=1 \
    UV_COMPILE_BYTECODE=1 \
    PATH=/home/camoufox/venv/bin:$PATH

# The environment belongs to the user that runs the browser, so `camoucat fetch`
# can store fpgen's model inside it.
RUN useradd --create-home camoufox && install -d -o camoufox -g camoufox /src
USER camoufox
WORKDIR /src

# Dependencies come from the lockfile alone.
COPY --chown=camoufox pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

# The system libraries Firefox, and so Camoufox, links against.
USER root
RUN playwright install-deps firefox && rm -rf /var/lib/apt/lists/*
USER camoufox

# Fetch the browser at build time, so a container starts without a download.
# Check the install as well, or a failed download would leave no browser.
RUN python -m camoucat fetch \
    && python -c "from camoucat.pkgman import installed_verstr; print(installed_verstr())"

COPY --chown=camoufox README.md ./
COPY --chown=camoufox src src
RUN uv sync --frozen --no-editable && rm -rf /src/*

WORKDIR /home/camoufox
EXPOSE 8000
ENTRYPOINT ["camoufox-rest", "--host", "0.0.0.0", "--port", "8000"]

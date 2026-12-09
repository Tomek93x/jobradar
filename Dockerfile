# syntax=docker/dockerfile:1

# --- build: install the package and its dependencies into a virtualenv ---
FROM python:3.13-slim AS build

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

WORKDIR /build
# Dependencies first, so a code change does not reinstall them (layer cache).
COPY pyproject.toml README.md ./
RUN mkdir -p src/jobradar && touch src/jobradar/__init__.py && pip install . && pip uninstall -y jobradar
COPY src ./src
RUN pip install --no-deps .

# --- runtime: the virtualenv, migrations and nothing else ---
FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    # Behind a reverse proxy (Ingress) set this to the proxy addresses (Helm sets it);
    # uvicorn then takes the client IP and scheme from X-Forwarded-* headers.
    FORWARDED_ALLOW_IPS=127.0.0.1

# Fixed numeric UID/GID: Kubernetes `runAsNonRoot` can verify it without /etc/passwd.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY alembic.ini ./
COPY migrations ./migrations
RUN mkdir -p /app/reports && chown app:app /app/reports

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["uvicorn", "jobradar.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

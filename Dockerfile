FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .
COPY alembic.ini ./
COPY migrations ./migrations

RUN useradd --create-home appuser && mkdir -p /app/reports && chown appuser /app/reports
USER appuser

EXPOSE 8000
CMD ["uvicorn", "jobradar.main:app", "--host", "0.0.0.0", "--port", "8000"]

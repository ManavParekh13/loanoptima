# Build context: repository root (needs backend/ and ml/models/).
#   docker build -f backend/Dockerfile -t loanoptima-api .
#   docker build -f backend/Dockerfile --target test -t loanoptima-api-test .

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install -r requirements.txt

# ---- test image: dev deps + full source, runs the suite ----
FROM base AS test
COPY backend/requirements-dev.txt .
RUN pip install -r requirements-dev.txt
COPY backend/ /app/backend/
COPY ml/ /app/ml/
ENV MODEL_DIR=/app/ml/models
CMD ["python", "-m", "pytest"]

# ---- runtime image ----
FROM base AS runtime
RUN groupadd --system app && useradd --system --gid app --home /app app
COPY backend/app /app/backend/app
COPY backend/alembic.ini /app/backend/alembic.ini
COPY backend/docker-entrypoint.sh /app/backend/docker-entrypoint.sh
COPY ml/models /app/ml/models
ENV MODEL_DIR=/app/ml/models
RUN chmod +x /app/backend/docker-entrypoint.sh && chown -R app:app /app
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2).status==200 else 1)"
ENTRYPOINT ["/app/backend/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers"]

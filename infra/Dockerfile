# UNTESTED in the authoring sandbox (no docker daemon was available). Build context = repository root:
#   docker build -f infra/Dockerfile -t fdt .
# Research prototype, NOT a medical device. Synthetic/demo use only; no encryption at rest, no authentication
# beyond an optional shared bearer token.

# ---- stage 1: build the web app
FROM node:22-slim AS web
WORKDIR /src/apps/web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build

# ---- stage 2: python runtime
FROM python:3.13-slim AS runtime
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY packages/ ./packages/
COPY services/ ./services/
RUN for d in packages/anatomical-schema services/ingestion services/anatomical-reconstruction \
             services/biomechanics services/surgical-planning services/validation services/registration services/api; do \
      pip install --no-deps "./$d"; \
    done
COPY --from=web /src/apps/web/dist /app/web-dist
RUN useradd --create-home --uid 10001 fdt && mkdir -p /data && chown fdt:fdt /data
USER fdt
ENV FDT_DATA_DIR=/data FDT_WEB_DIST=/app/web-dist FDT_WORKERS=1
EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"
CMD ["python", "-m", "uvicorn", "fdt_api.app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY package*.json ./
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca; fi; npm ci
COPY ui.* ./
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 DATA=/data OMP_THREAD_LIMIT=1 TOKENIZERS_PARALLELISM=false HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr-eng tesseract-ocr fonts-dejavu-core curl && rm -rf /var/lib/apt/lists/* && mkdir /data && chown 10001 /data
COPY requirements.txt checksums setup-model.sh ./
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca CURL_CA_BUNDLE=/run/secrets/ca; fi; pip install --no-cache-dir -r requirements.txt && sh setup-model.sh
COPY --chmod=644 *.py schema.sql ./
COPY --chmod=644 static/index.html static/
COPY --from=web /web/static/ static/
RUN mkdir /auth && chown 10001 /auth && chmod 700 /auth && chmod 755 static && chmod 644 static/*
USER 10001:10001
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8000","--no-access-log"]

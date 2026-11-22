# RepoRead AI — single-container deployment.
# Python serves Flask with Waitress; Node 22 runs the loopback Gemini sidecar.

FROM node:22-slim AS node-runtime

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=5000 \
    DATABASE_PATH=/data/reporead.db \
    GEMINI_MODEL=gemini-2.5-flash \
    GEMINI_SERVICE_URL=http://127.0.0.1:5051 \
    GEMINI_SERVICE_PORT=5051 \
    GEMINI_SERVICE_AUTOSTART=1 \
    GEMINI_REQUEST_TIMEOUT=120

WORKDIR /app

# Copy the official Node runtime and npm from the Node image.
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node-runtime /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

COPY requirements.txt requirements-prod.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-prod.txt

COPY gemini-service/package.json gemini-service/package-lock.json* ./gemini-service/
RUN cd gemini-service && npm ci --omit=dev --no-audit --no-fund

COPY . .

RUN mkdir -p /data
VOLUME ["/data"]

EXPOSE 5000

CMD ["sh", "-c", "waitress-serve --host=0.0.0.0 --port=${PORT:-5000} app:app"]

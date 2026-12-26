# Everything needed to run every test, browser included: `docker compose run --rm tests`
FROM node:22-bookworm-slim AS node

FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH=/browsers
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
WORKDIR /repo
COPY backend/requirements.txt backend/requirements-dev.txt backend/
# libatomic1: Playwright's own Node needs it, and the slim image does not have it.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
 && pip install --no-cache-dir -r backend/requirements-dev.txt \
 && playwright install --with-deps chromium
COPY frontend/package.json frontend/package-lock.json frontend/
RUN cd frontend && npm ci
COPY backend backend
COPY frontend frontend
COPY e2e e2e
COPY deploy/run-tests.sh deploy/
CMD ["sh", "deploy/run-tests.sh"]

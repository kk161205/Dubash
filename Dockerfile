# The public website: the web app and the server together.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app/server
COPY server/ ./
RUN pip install --no-cache-dir -e .
COPY agent/ /app/agent/
COPY --from=web /web/dist /app/web/dist
ENV PUBLIC_DEMO=true DATA_DIR=/tmp/dubash
RUN useradd --no-create-home dubash
USER dubash
# The host decides the port, and its proxy knows the visitor's address.
CMD ["sh", "-c", "exec uvicorn --factory dubash.main:create_app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*'"]

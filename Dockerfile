# 管理台前端构建（仅构建期需要 Node；运行期只有 Python）
FROM node:22-alpine AS web

WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY server/ ./server/
# 前端产物随镜像提供：/admin 由 FastAPI 同源托管
# web 阶段 WORKDIR=/web，vite.config.ts 的 outDir=../server/static/admin → /server/static/admin
COPY --from=web /server/static/admin ./server/static/admin/
COPY README.md ./

ENV PYTHONUNBUFFERED=1

EXPOSE 31799
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:31799/health', timeout=3)" || exit 1

ENTRYPOINT ["python3", "-m", "server"]
CMD ["serve", "--host", "0.0.0.0", "--data-dir", "/data", "--port", "31799"]

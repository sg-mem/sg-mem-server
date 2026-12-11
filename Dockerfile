FROM python:3.12-slim

WORKDIR /app

# 仅标准库依赖，无需 pip install
COPY server/ ./server/
COPY README.md ./

ENV PYTHONUNBUFFERED=1

EXPOSE 31799
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:31799/health', timeout=3)" || exit 1

ENTRYPOINT ["python3", "server/memory_server.py"]
CMD ["--host", "0.0.0.0", "--data-dir", "/data", "--port", "31799"]

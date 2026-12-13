FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --system relay
USER relay
ENV RELAY_BIND=0.0.0.0:8765
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import os,sys,urllib.request; port=(os.environ.get('RELAY_BIND') or '').rpartition(':')[2] or '8765'; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+port+'/health', timeout=2).status == 200 else 1)"
CMD ["voiceml-relay"]

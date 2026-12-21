FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
WORKDIR /app
COPY pyproject.toml README.md LICENSE uv.lock requirements.txt build-requirements.txt build-requirements.in ./
COPY src ./src
RUN pip install --no-cache-dir --require-hashes -r build-requirements.txt \
    && pip wheel --no-deps --no-build-isolation --wheel-dir /dist .

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
COPY --from=build /dist /dist
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt \
    && pip install --no-cache-dir --no-deps /dist/*.whl \
    && pip check \
    && useradd --system relay
USER relay
ENV RELAY_BIND=0.0.0.0:8765
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import os,sys,urllib.request; port=(os.environ.get('RELAY_BIND') or '').rpartition(':')[2] or '8765'; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+port+'/health', timeout=2).status == 200 else 1)"
CMD ["voiceml-relay"]

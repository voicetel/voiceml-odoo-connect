# Test-only image: the development image plus Chrome for Odoo's browser tests.
ARG BASE=voiceml-odoo:test
FROM ${BASE}
USER root
ARG CHROME_VERSION=159.0.8154.112
ARG CHROME_SHA256=6b10f4a9d82f26bff4c2ad4884f3ff955245de7cd8c9ec0745eee485fdd2f4eb
COPY requirements.txt /tmp/requirements.txt
RUN apt-get update \
    && curl -fsSL -o /tmp/chrome.zip \
        "https://storage.googleapis.com/chrome-for-testing-public/${CHROME_VERSION}/linux64/chrome-linux64.zip" \
    && echo "${CHROME_SHA256}  /tmp/chrome.zip" | sha256sum -c - \
    && apt-get install -y --no-install-recommends \
        unzip libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 \
        libdrm2 libdbus-1-3 libxkbcommon0 libatspi2.0-0 libx11-6 \
        libx11-xcb1 libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 \
        libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2t64 \
    && unzip -q /tmp/chrome.zip -d /opt/google \
    && mv /opt/google/chrome-linux64 /opt/google/chrome \
    && ln -s /opt/google/chrome/chrome /usr/bin/google-chrome \
    && pip install --no-cache-dir --break-system-packages --require-hashes \
        -r /tmp/requirements.txt \
    && rm -rf /tmp/chrome.zip /tmp/requirements.txt /var/lib/apt/lists/*
USER odoo

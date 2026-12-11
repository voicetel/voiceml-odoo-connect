# Test-only image: the development image plus Chrome for Odoo's browser tests.
ARG BASE=voiceml-odoo:test
FROM ${BASE}
USER root
RUN apt-get update \
    && curl -fsSL -o /tmp/chrome.deb \
        https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
    && apt-get install -y --no-install-recommends /tmp/chrome.deb \
    && pip install --no-cache-dir --break-system-packages websocket-client \
    && rm -rf /tmp/chrome.deb /var/lib/apt/lists/*
USER odoo

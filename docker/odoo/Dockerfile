FROM odoo:20.0@sha256:6db78f0b6876775dca62bd693b847e589b0c6b9c49ff5dea3a805c0f614d0655
USER root
# typing_extensions comes from a Debian package pip cannot uninstall
COPY odoo-requirements.txt /tmp/odoo-requirements.txt
RUN pip install --no-cache-dir --break-system-packages --ignore-installed \
        --require-hashes -r /tmp/odoo-requirements.txt
USER odoo

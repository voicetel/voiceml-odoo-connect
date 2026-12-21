FROM odoo:19.0@sha256:0b0bac1f55c6d36fbad228601eba490ba7ac819d8e08eb8c25221675ebc10de7
USER root
# typing_extensions comes from a Debian package pip cannot uninstall
COPY docker/odoo-requirements.txt /tmp/odoo-requirements.txt
RUN pip install --no-cache-dir --break-system-packages --ignore-installed \
        --require-hashes -r /tmp/odoo-requirements.txt
USER odoo

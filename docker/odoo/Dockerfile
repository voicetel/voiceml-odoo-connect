FROM odoo:19.0
USER root
# typing_extensions comes from a Debian package pip cannot uninstall
RUN pip install --no-cache-dir --break-system-packages --ignore-installed \
        "typing_extensions>=4.16" \
    && pip install --no-cache-dir --break-system-packages voiceml==0.9.9 packaging
USER odoo

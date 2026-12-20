from odoo.tools.sql import column_exists, rename_column

# the browser phone settings of voiceml_twilio_phone, now the connector's own
COMPANY_COLUMNS = {
    "voiceml_twilio_phone_enabled": "voiceml_phone_enabled",
    "voiceml_twilio_signing_sid": "voiceml_signing_key_sid",
    "voiceml_twilio_signing_secret": "voiceml_signing_key_secret",
    "voiceml_twilio_phone_app_sid": "voiceml_phone_app_sid",
}
MERGED = "voiceml_twilio_inbound"


def migrate(cr, version):
    """The browser phone moves to the provider's RTC SDK.

    The SIP models go away by themselves at the end of the upgrade. What is
    kept: the Twilio browser phone's settings, under the connector's names,
    and who rings in the browser, from either the SIP flag or the Twilio
    add-on's. voiceml_twilio_inbound is merged into the connector.
    """
    if not version:
        return
    for old, new in COMPANY_COLUMNS.items():
        if column_exists(cr, "res_company", old) and not column_exists(
            cr, "res_company", new
        ):
            rename_column(cr, "res_company", old, new)
    _merge_ring_flags(cr)
    _merge_inbound_module(cr)


def _merge_ring_flags(cr):
    """One flag for both providers: the user rang in the browser before."""
    if not column_exists(cr, "res_users", "voiceml_ring_sip"):
        return
    if not column_exists(cr, "res_users", "voiceml_ring_browser"):
        rename_column(cr, "res_users", "voiceml_ring_sip", "voiceml_ring_browser")
        return
    # both are company-dependent: {company id: value}; a company where either
    # was set keeps ringing the browser
    cr.execute(
        """
        UPDATE res_users
           SET voiceml_ring_browser = COALESCE(voiceml_ring_browser, '{}'::jsonb)
               || (SELECT jsonb_object_agg(key, true)
                     FROM jsonb_each(voiceml_ring_sip)
                    WHERE value = 'true'::jsonb)
         WHERE EXISTS (SELECT 1
                         FROM jsonb_each(voiceml_ring_sip)
                        WHERE value = 'true'::jsonb)
        """
    )


def _merge_inbound_module(cr):
    """Take over the field of the merged module, drop the rest of it."""
    cr.execute(
        """
        DELETE FROM ir_ui_view
         WHERE id IN (SELECT res_id
                        FROM ir_model_data
                       WHERE module = %s AND model = 'ir.ui.view')
        """,
        (MERGED,),
    )
    cr.execute(
        """
        UPDATE ir_model_data AS data
           SET module = 'voiceml_connector'
         WHERE data.module = %s
           AND data.model = 'ir.model.fields'
           AND NOT EXISTS (SELECT 1
                             FROM ir_model_data AS other
                            WHERE other.module = 'voiceml_connector'
                              AND other.name = data.name)
        """,
        (MERGED,),
    )
    cr.execute("DELETE FROM ir_model_data WHERE module = %s", (MERGED,))
    cr.execute(
        """
        UPDATE ir_module_module
           SET state = 'uninstalled', latest_version = NULL
         WHERE name = %s AND state != 'uninstalled'
        """,
        (MERGED,),
    )

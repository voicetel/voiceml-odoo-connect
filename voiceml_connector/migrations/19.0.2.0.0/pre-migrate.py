from odoo.tools import SQL
from odoo.tools.sql import column_exists, rename_column

# the browser phone settings of voiceml_twilio_phone, now the connector's own
COMPANY_COLUMNS = {
    "voiceml_twilio_phone_enabled": "voiceml_phone_enabled",
    "voiceml_twilio_signing_sid": "voiceml_signing_key_sid",
    "voiceml_twilio_signing_secret": "voiceml_signing_key_secret",
    "voiceml_twilio_phone_app_sid": "voiceml_phone_app_sid",
}
MERGED = "voiceml_twilio_inbound"
# the tables of the models the browser phone no longer has. Models of the same
# names came back later with other columns, so the old tables go before
# the new ones are made; the credentials held SIP passwords in clear
GONE = (
    "voiceml_sip_credential",
    "voiceml_sip_credential_list",
    "voiceml_sip_domain",
    "voiceml_browser_call",
)


def migrate(cr, version):
    """The browser phone moves to the provider's RTC SDK.

    The SIP tables are dropped. What is kept: the Twilio browser phone's
    settings, under the connector's names, who rings in the browser, from
    either the SIP flag or the Twilio add-on's, and each user's favorites.
    voiceml_twilio_inbound is merged into the connector.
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
    _keep_favorites(cr)
    for table in GONE:
        cr.execute(SQL("DROP TABLE IF EXISTS %s CASCADE", SQL.identifier(table)))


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


def _keep_favorites(cr):
    """Set aside the browser keys of each user's favorites on the SIP phone.

    The SIP phone stored them as voiceml.phone.favorites:<domain>:<extension>;
    the browser phone moves them under its own key the next time it signs in. A
    user had one for each extension, so for each company: all are kept, one a line.
    The column they go to is made later in the upgrade: post-migrate fills it.
    """
    if not column_exists(cr, "voiceml_sip_credential", "password"):
        return
    cr.execute(
        """
        CREATE TABLE voiceml_old_favorites AS
        SELECT c.user_id,
               string_agg(
                   DISTINCT 'voiceml.phone.favorites:' || d.domain_name || ':'
                            || c.username,
                   E'\\n'
               ) AS keys
          FROM voiceml_sip_credential AS c
          JOIN voiceml_sip_domain AS d ON d.id = c.domain_id
         WHERE c.user_id IS NOT NULL AND c.password IS NOT NULL
      GROUP BY c.user_id
        """
    )

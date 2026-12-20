from odoo.tools import SQL

# the tables of the models the browser phone no longer has: an upgrade drops
# their metadata, not their rows, and the credentials held SIP passwords
GONE = (
    "voiceml_sip_credential",
    "voiceml_sip_credential_list",
    "voiceml_sip_domain",
    "voiceml_browser_call",
)


def migrate(cr, version):
    if not version:
        return
    _keep_favorites(cr)
    for table in GONE:
        cr.execute(SQL("DROP TABLE IF EXISTS %s CASCADE", SQL.identifier(table)))


def _keep_favorites(cr):
    """The browser key of each user's favorites on the SIP phone.

    The SIP phone stored them as voiceml.phone.favorites:<domain>:<extension>;
    the browser phone moves them under its own key the next time it signs in.
    """
    cr.execute("SELECT to_regclass('voiceml_sip_credential')")
    if not cr.fetchone()[0]:
        return
    cr.execute(
        """
        UPDATE res_users AS u
           SET voiceml_phone_favorites_from = favorites.key
          FROM (SELECT DISTINCT ON (c.user_id)
                       c.user_id,
                       'voiceml.phone.favorites:' || d.domain_name || ':'
                       || c.username AS key
                  FROM voiceml_sip_credential AS c
                  JOIN voiceml_sip_domain AS d ON d.id = c.domain_id
                 WHERE c.user_id IS NOT NULL AND c.password IS NOT NULL
              ORDER BY c.user_id, c.id) AS favorites
         WHERE u.id = favorites.user_id
        """
    )

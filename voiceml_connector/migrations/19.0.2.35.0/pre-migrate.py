from odoo.tools import SQL
from odoo.tools.sql import column_exists


def migrate(cr, version):
    """Give legacy automatically created SMS partners their one company.

    Inbound and panel texts used to create a globally shared partner named
    after the number. A partner whose SMS messages all belong to one company
    is such an automatic partner when its name is its phone number; move it
    to that company. Named shared contacts and numbers used by more than one
    company are left untouched rather than guessed at.
    """
    if not version:
        return
    cr.execute("SELECT to_regclass('res_partner')")
    if not cr.fetchone()[0]:
        return
    # an upgrade from before 19.0.2.8.0 makes this column after this script; the
    # texts of those versions are known by their message id
    ours = SQL("message.message_id LIKE %s", "<voiceml-%")
    if column_exists(cr, "mail_message", "voiceml_sms_number"):
        ours = SQL("%s OR message.voiceml_sms_number IS NOT NULL", ours)
    cr.execute(
        SQL(
            """
        UPDATE res_partner AS partner
           SET company_id = messages.company_id
          FROM (
                SELECT message.res_id AS partner_id,
                       MIN(message.record_company_id) AS company_id
                  FROM mail_message AS message
                 WHERE message.model = 'res.partner'
                   AND message.res_id IS NOT NULL
                   AND message.message_type = 'sms'
                   AND message.record_company_id IS NOT NULL
                   AND (%s)
                 GROUP BY message.res_id
                HAVING COUNT(DISTINCT message.record_company_id) = 1
               ) AS messages
         WHERE partner.id = messages.partner_id
           AND partner.company_id IS NULL
           AND (
                partner.name = partner.phone_sanitized
                OR partner.name = partner.phone
           )
        """,
            ours,
        )
    )

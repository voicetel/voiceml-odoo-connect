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
    cr.execute(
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
                   AND (
                        message.message_id LIKE '<voiceml-%%'
                        OR message.voiceml_sms_number IS NOT NULL
                   )
                 GROUP BY message.res_id
                HAVING COUNT(DISTINCT message.record_company_id) = 1
               ) AS messages
         WHERE partner.id = messages.partner_id
           AND partner.company_id IS NULL
           AND (
                partner.name = partner.phone_sanitized
                OR partner.name = partner.phone
           )
        """
    )

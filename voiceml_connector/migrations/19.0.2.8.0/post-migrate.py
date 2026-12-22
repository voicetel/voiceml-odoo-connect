def migrate(cr, version):
    """Put the texts sent and received before 19.0.2.8.0 in their conversations.

    A text Odoo received through the connector's webhook is named by its
    message id and has the sender as author; a text Odoo sent has an SMS
    notification naming the number. Raw SQL: the whole table at once.
    """
    if not version:
        return
    cr.execute(
        """
        UPDATE mail_message m
           SET voiceml_sms_number = p.phone_sanitized,
               voiceml_sms_inbound = TRUE
          FROM res_partner p
         WHERE m.author_id = p.id
           AND m.message_type = 'sms'
           AND m.message_id LIKE '<voiceml-%%'
           AND p.phone_sanitized IS NOT NULL
           AND m.voiceml_sms_number IS NULL
        """
    )
    cr.execute(
        """
        UPDATE mail_message m
           SET voiceml_sms_number = n.sms_number
          FROM (
                SELECT mail_message_id, MIN(sms_number) AS sms_number
                  FROM mail_notification
                 WHERE notification_type = 'sms'
                   AND sms_number IS NOT NULL
              GROUP BY mail_message_id
               ) n
         WHERE n.mail_message_id = m.id
           AND m.message_type = 'sms'
           AND m.voiceml_sms_number IS NULL
        """
    )

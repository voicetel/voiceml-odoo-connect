from odoo.tools.sql import table_exists


def migrate(cr, version):
    """Give each user the favorites keys that pre-migrate set aside."""
    if not version or not table_exists(cr, "voiceml_old_favorites"):
        return
    cr.execute(
        """
        UPDATE res_users AS u
           SET voiceml_phone_favorites_from = favorites.keys
          FROM voiceml_old_favorites AS favorites
         WHERE u.id = favorites.user_id
        """
    )
    cr.execute("DROP TABLE voiceml_old_favorites")

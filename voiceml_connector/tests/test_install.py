from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInstall(TransactionCase):
    def test_groups(self):
        user = self.env.ref("voiceml_connector.group_voiceml_user")
        admin = self.env.ref("voiceml_connector.group_voiceml_admin")
        self.assertIn(user, admin.all_implied_ids)
        self.assertIn(self.env.ref("base.group_user"), user.all_implied_ids)
        for xmlid in ("group_voiceml_webhook", "group_voiceml_relay"):
            group = self.env.ref(f"voiceml_connector.{xmlid}")
            # Odoo marks every group but its light ones as a regular user's
            self.assertLessEqual(
                group.implied_ids,
                self.env.ref("base.group_user_regular"),
                "technical groups imply nothing",
            )

from odoo import fields, models


class VoiceMLConferenceParticipant(models.Model):
    """One leg in a browser-phone conference, with its Odoo display name."""

    _name = "voiceml.phone.conference.participant"
    _description = "Browser Phone Conference Participant"
    _order = "id"

    conference_id = fields.Many2one(
        "voiceml.phone.conference", required=True, ondelete="cascade"
    )
    # The browser-call row for the host or a browser-invited colleague.
    phone_call_id = fields.Many2one("voiceml.phone.call", ondelete="set null")
    call_sid = fields.Char(readonly=True, index=True)
    # The provider label is an opaque correlation key, not a display name.
    marker = fields.Char(required=True, readonly=True)
    label = fields.Char("Participant", readonly=True)
    number = fields.Char(readonly=True)
    user_id = fields.Many2one("res.users", readonly=True, ondelete="set null")
    status = fields.Char(default="connecting", readonly=True)
    # Set only when the provider confirms the leg joined, not when TwiML is issued.
    joined = fields.Boolean(default=False, readonly=True)
    muted = fields.Boolean(readonly=True)
    hold = fields.Boolean(readonly=True)
    is_host = fields.Boolean(readonly=True)

    _marker_uniq = models.Constraint(
        "UNIQUE (conference_id, marker)", "A participant marker is used once."
    )

    def write(self, vals):
        conference_id = vals.get("conference_id")
        if conference_id:
            self.env["voiceml.phone.conference"].browse(conference_id).check_access(
                "read"
            )
        return super().write(vals)

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import format_date


class VoiceMLHoliday(models.Model):
    """A date on which a number's weekly schedule does not apply.

    The date is a calendar date in the number's timezone. Equal opening and
    closing hours close the whole day; other hours replace the weekday's.
    """

    _name = "voiceml.holiday"
    _description = "VoiceML Holiday"
    _order = "date, id"
    _rec_name = "display_name"

    number_id = fields.Many2one(
        "voiceml.number", required=True, ondelete="cascade", index=True
    )
    name = fields.Char("Occasion")
    date = fields.Date(required=True)
    open = fields.Float(
        "Opens",
        default=0.0,
        help="Hour, 0-24. Equal opening and closing hours close the whole day.",
    )
    close = fields.Float(
        "Closes",
        default=0.0,
        help="Hour, 0-24. An earlier hour than the opening closes after midnight.",
    )
    display_name = fields.Char(compute="_compute_display_name")

    _date_uniq = models.Constraint(
        "UNIQUE (number_id, date)", "A date has one schedule."
    )

    @api.constrains("open", "close")
    def _check_hours(self):
        for holiday in self:
            if not (0 <= holiday.open <= 24 and 0 <= holiday.close <= 24):
                raise ValidationError(self.env._("Open and close hours are 0 to 24."))

    @api.depends("name", "date")
    def _compute_display_name(self):
        for holiday in self:
            label = format_date(self.env, holiday.date) if holiday.date else ""
            holiday.display_name = (
                f"{holiday.name} ({label})" if holiday.name else label
            )

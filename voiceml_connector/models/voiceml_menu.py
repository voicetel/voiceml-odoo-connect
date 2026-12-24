import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools.markup import E, response
from ..tools.spoken import say, spoken_text
from .voiceml_number import E164


# spoken defaults, in the language of ``env`` (see tools.spoken.spoken_text)
def default_welcome(env):
    return env._("Thanks for calling.")


def default_invalid(env):
    return env._("Sorry, that is not a valid option.")


DIGIT = re.compile(r"^[0-9*#]$")
# times the menu is played to a caller who presses nothing, before goodbye
MAX_SILENT = 3


class VoiceMLMenu(models.Model):
    """A spoken menu: press a digit to reach a destination."""

    _name = "voiceml.menu"
    _description = "VoiceML Menu"
    _order = "name"

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    welcome = fields.Text(
        "Welcome Message",
        required=True,
        default=lambda self: default_welcome(self.env.company._voiceml_spoken()),
    )
    invalid = fields.Text(
        "Invalid Message",
        default=lambda self: default_invalid(self.env.company._voiceml_spoken()),
    )
    timeout = fields.Integer("Gather Timeout", default=5)
    option_ids = fields.One2many("voiceml.menu.option", "menu_id", "Options")

    @api.constrains("timeout")
    def _check_timeout(self):
        for menu in self:
            if not 1 <= menu.timeout <= 30:
                raise ValidationError(
                    self.env._("The gather timeout is 1 to 30 seconds.")
                )

    @api.constrains("company_id")
    def _check_company(self):
        options = self.option_ids | self.env["voiceml.menu.option"].search(
            [("submenu_id", "in", self.ids)]
        )
        options._check_option()
        # the numbers that answer with it, as their own check would say
        self.env["voiceml.number"].search(
            [("menu_id", "in", self.ids)]
        )._check_destination_company()

    def _voiceml_prompt(self, env=None):
        """The welcome and the options, in ``env``'s language (the spoken one)."""
        self.ensure_one()
        env = env if env is not None else self.company_id._voiceml_spoken()
        parts = [spoken_text(env, self.welcome, default_welcome)]
        parts += [
            env._("Press %(digit)s for %(label)s.", digit=o.digit, label=o.label)
            for o in self.option_ids
            if o._voiceml_leads_somewhere()
        ]
        return " ".join(parts).strip()

    def _voiceml_document(self, company, invalid=False, silent=0, notice=None):
        """The <Gather> document for this menu, or for one of its options.

        A caller who presses nothing hears it again, ``MAX_SILENT`` times in all:
        without the <Redirect> the call would end after the timeout, unsaid.
        """
        self.ensure_one()
        env = company._voiceml_spoken(self.env)
        sorry = (
            invalid and self.invalid and spoken_text(env, self.invalid, default_invalid)
        )
        prompt = (
            (f"{notice} " if notice else "")
            + (f"{sorry} " if sorry else "")
            + self._voiceml_prompt(env)
        )
        action = company._voiceml_signed_url(f"/voiceml/webhook/menu/{self.id}")
        again = company._voiceml_signed_url(
            f"/voiceml/webhook/menu/{self.id}/silent/{silent + 1}"
        )
        return response(
            E(
                "Gather",
                say(env, prompt[:1600]),
                numDigits=1,
                finishOnKey="",  # # is a selectable menu option
                timeout=self.timeout,
                action=action,
            ),
            E("Redirect", again) if again else None,
        )


class VoiceMLMenuOption(models.Model):
    _name = "voiceml.menu.option"
    _description = "VoiceML Menu Option"
    _order = "digit"

    menu_id = fields.Many2one("voiceml.menu", required=True, ondelete="cascade")
    digit = fields.Char(size=1, required=True)
    label = fields.Char(required=True)
    user_id = fields.Many2one(
        "res.users", "Dial a User", domain=[("share", "=", False)]
    )
    phone = fields.Char("Dial a Number")
    # a menu an option leads to is not deleted from under it
    submenu_id = fields.Many2one("voiceml.menu", "Go to a Menu", ondelete="restrict")
    action = fields.Selection([("hangup", "Hang up")])

    _digit_uniq = models.Constraint(
        "UNIQUE (menu_id, digit)", "Each key can be used only once in a menu."
    )

    def _voiceml_leads_somewhere(self):
        """Whether the option has a destination: a user it had may be gone."""
        self.ensure_one()
        option = self.sudo()  # user_id is a res.users link
        return bool(
            option.user_id or option.phone or option.submenu_id or option.action
        )

    @api.constrains("menu_id", "digit", "user_id", "phone", "submenu_id", "action")
    def _check_option(self):
        for option in self:
            if not DIGIT.fullmatch(option.digit or ""):
                raise ValidationError(self.env._("The key is one of 0-9, * or #."))
            destinations = sum(
                bool(option[name]) for name in ("user_id", "phone", "submenu_id")
            ) + bool(option.action)
            if destinations != 1:
                raise ValidationError(self.env._("Choose one destination per option."))
            if option.phone and not E164.fullmatch(option.phone):
                raise ValidationError(
                    self.env._("Use an E.164 number, such as +15005550006.")
                )
            company = option.menu_id.company_id
            if option.user_id and company not in option.user_id.company_ids:
                raise ValidationError(
                    self.env._("The user must belong to the menu's company.")
                )
            if option.submenu_id and option.submenu_id.company_id != company:
                raise ValidationError(
                    self.env._("The submenu must belong to the menu's company.")
                )

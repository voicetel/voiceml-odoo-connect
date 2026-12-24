import logging
import re

import voiceml
from jinja2 import TemplateError, select_autoescape
from jinja2.exceptions import SecurityError
from jinja2.sandbox import SandboxedEnvironment
from voiceml.models import CreateApplicationRequest, UpdateApplicationRequest

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.safe_eval import test_python_expr

_logger = logging.getLogger(__name__)
ROUTE_METHOD = re.compile(r"^voiceml_route_[a-z0-9_]{1,50}$")
# the longest document an app may answer with: Twilio's limit for TwiML
MAX_DOCUMENT = 64 * 1024
# the largest integer a template may compute with * or **
MAX_BITS = 4096


class AppSandbox(SandboxedEnvironment):
    """The markup apps' sandbox: no repetition or power beyond a document.

    The output is cut at MAX_DOCUMENT while it renders; the operators that
    build a huge value in one step are refused before they run.
    """

    intercepted_binops = frozenset(["*", "**"])

    def call_binop(self, context, operator, left, right):
        ints = isinstance(left, int) and isinstance(right, int)
        if operator == "**":
            too_big = ints and right > 0 and left.bit_length() * right > MAX_BITS
        elif ints:
            too_big = left.bit_length() + right.bit_length() > MAX_BITS
        else:
            too_big = any(
                isinstance(seq, str | bytes | list | tuple)
                and isinstance(count, int)
                and len(seq) * count > MAX_DOCUMENT
                for seq, count in ((left, right), (right, left))
            )
        if too_big:
            raise SecurityError("the value would be too large for a call")
        return super().call_binop(context, operator, left, right)


# Templates always render TwiML/XML, including when compiled from a string.
# Jinja escapes &, <, >, " and ' with numeric references, which are valid in
# both element text and attribute values.
JINJA = AppSandbox(
    autoescape=select_autoescape(
        enabled_extensions=("xml",), default_for_string=True, default=True
    )
)
JINJA.globals.pop("lipsum", None)  # paragraphs of filler, unbounded


def render_markup(markup, params):
    """The template's output as bytes, or None once it passes MAX_DOCUMENT."""
    size, parts = 0, []
    for part in JINJA.from_string(markup or "").generate(params=params):
        size += len(part)
        if size > MAX_DOCUMENT:
            return None
        parts.append(part)
    return "".join(parts).encode()


class VoiceMLApp(models.Model):
    _name = "voiceml.app"
    _description = "VoiceML App"
    _order = "name"

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    app_type = fields.Selection(
        [("markup", "Markup"), ("python", "Python"), ("method", "Method")],
        "Type",
        required=True,
        default="markup",
    )
    markup = fields.Text(
        help="A TwiML template; the request parameters are in `params`."
    )
    code = fields.Text(
        "Python Code",
        help="Set `response` to E(...) elements; `params` holds the request.",
    )
    method_model_id = fields.Many2one("ir.model", ondelete="cascade")
    method_name = fields.Char("Method", help="A method named voiceml_route_*.")
    sid = fields.Char("Remote SID", readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        self._check_code_writer(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        if "code" in vals and any(
            (app.code or "") != (vals["code"] or "") for app in self
        ):
            self._check_code_writer([vals])
        return super().write(vals)

    def _check_code_writer(self, vals_list):
        """A Python app's code runs on every call with no time limit, like a
        server action's: only system administrators write it."""
        if self.env.is_superuser() or self.env.user.has_group("base.group_system"):
            return
        if any(vals.get("code") for vals in vals_list):
            raise AccessError(
                self.env._("Only system administrators can write a Python app's code.")
            )

    @api.constrains("company_id")
    def _check_numbers_company(self):
        # a number of another company could not read it at call time
        self.env["voiceml.number"].search(
            [("app_id", "in", self.ids)]
        )._check_destination_company()

    @api.constrains("app_type", "method_model_id", "method_name")
    def _check_method(self):
        for app in self.filtered(lambda a: a.app_type == "method"):
            name = app.method_name or ""
            model = app.method_model_id.model
            if (
                not model
                or not ROUTE_METHOD.fullmatch(name)
                or not callable(getattr(self.env[model], name, None))
            ):
                raise ValidationError(
                    self.env._("Choose a model with a method named voiceml_route_*.")
                )

    @api.constrains("app_type", "markup", "code")
    def _check_source(self):
        for app in self:
            error = False
            try:
                if app.app_type == "markup":
                    JINJA.parse(app.markup or "")
                elif app.app_type == "python":
                    error = test_python_expr(app.code or "", mode="exec")
            except (TemplateError, NameError) as exc:  # NameError: a dunder name
                error = str(exc)
            if error:
                raise ValidationError(self.env._("The app cannot run: %s", error))

    def _voiceml_url(self):
        self.ensure_one()
        return self.company_id._voiceml_signed_url(f"/voiceml/webhook/app/{self.id}")

    def _voiceml_mirror(self, sdk, known=None):
        """Make the provider's Application of this app point at Odoo.

        ``known``: the account's Applications by Voice URL. One already pointing
        at this app (made by a sync that failed later) is used, not duplicated.
        """
        self.ensure_one()
        fields_ = {
            "FriendlyName": self.name[:64],
            "VoiceUrl": self._voiceml_url(),
            "VoiceMethod": "POST",
        }
        candidates = [self.sid, (known or {}).get(fields_["VoiceUrl"])]
        for sid in dict.fromkeys(filter(None, candidates)):
            try:
                sdk.applications.update(sid, UpdateApplicationRequest(**fields_))
            except voiceml.NotFoundError:
                _logger.info("Remote application %s is gone", sid)
                continue
            if sid != self.sid:
                self.sid = sid
            return
        self.sid = sdk.applications.create(CreateApplicationRequest(**fields_)).sid

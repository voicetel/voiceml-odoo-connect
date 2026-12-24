import logging
import re

import voiceml
from jinja2 import TemplateError, select_autoescape
from jinja2.sandbox import SandboxedEnvironment
from voiceml.models import CreateApplicationRequest, UpdateApplicationRequest

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import test_python_expr

_logger = logging.getLogger(__name__)
ROUTE_METHOD = re.compile(r"^voiceml_route_[a-z0-9_]{1,50}$")
# Templates always render TwiML/XML, including when compiled from a string.
# Jinja escapes &, <, >, " and ' with numeric references, which are valid in
# both element text and attribute values.
JINJA = SandboxedEnvironment(
    autoescape=select_autoescape(
        enabled_extensions=("xml",), default_for_string=True, default=True
    )
)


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

    def _voiceml_mirror(self, sdk):
        self.ensure_one()
        fields_ = {
            "FriendlyName": self.name[:64],
            "VoiceUrl": self._voiceml_url(),
            "VoiceMethod": "POST",
        }
        if self.sid:
            try:
                sdk.applications.update(self.sid, UpdateApplicationRequest(**fields_))
                return
            except voiceml.NotFoundError:
                _logger.info("Remote application %s is gone, recreating it", self.sid)
        self.sid = sdk.applications.create(CreateApplicationRequest(**fields_)).sid

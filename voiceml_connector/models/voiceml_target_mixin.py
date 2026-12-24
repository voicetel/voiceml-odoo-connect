import ast

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

SCALARS = (str, int, float, bool, type(None))
SKIP_FIELDS = {"id", "create_uid", "create_date", "write_uid", "write_date"}


class VoiceMLTargetMixin(models.AbstractModel):
    """A model inheriting mail.thread plus default values for new records."""

    _name = "voiceml.target.mixin"
    _description = "VoiceML Record Target"

    target_model_id = fields.Many2one(
        "ir.model",
        domain=[("is_mail_thread", "=", True), ("transient", "=", False)],
        ondelete="set null",
    )
    target_defaults = fields.Text(
        "Default Values", help="A Python dict literal, such as {'user_id': 2}."
    )

    @api.constrains("target_model_id", "target_defaults")
    def _check_target(self):
        for record in self:
            values = record._voiceml_target_defaults()
            record._voiceml_check_target_rights(values)

    def _voiceml_check_target_rights(self, values):
        """Who sets the target may create its records with these values.

        They are created elevated, for a webhook or an agent: without this a
        VoiceML Administrator could have records made in models, with values,
        or pointing at records, that they cannot touch themselves.
        """
        self.ensure_one()
        # the user who set it, also when the check runs in a sudo flush; the
        # superuser (install, upgrade) is not asked
        user = self.env.user
        if user._is_superuser() or not self.target_model_id:
            return
        model = self.env[self.target_model_id.model].with_user(user)
        model.check_access("create")
        for name, value in values.items():
            field = model._fields[name]
            if not model._has_field_access(field, "write"):
                raise AccessError(
                    self.env._(
                        "You may not set %(field)s on %(model)s.",
                        field=name,
                        model=model._name,
                    )
                )
            if field.type == "many2one" and value:
                if not isinstance(value, int) or isinstance(value, bool):
                    raise ValidationError(
                        self.env._("%s takes the id of a record.", name)
                    )
                self.env[field.comodel_name].with_user(user).browse(value).check_access(
                    "read"
                )

    @api.model
    def _voiceml_partner_link(self, fields_map):
        """The field of a target model that links a record to a contact."""
        return next(
            (
                name
                for name in ("partner_id", "parent_id")
                if name in fields_map and fields_map[name].comodel_name == "res.partner"
            ),
            None,
        )

    def _voiceml_target_defaults(self):
        self.ensure_one()
        if not self.target_model_id:
            if self.target_defaults:
                raise ValidationError(self.env._("Choose a target model first."))
            return {}
        model = self.env[self.target_model_id.model]
        if "message_post" not in dir(model):
            raise ValidationError(self.env._("The target model must have a chatter."))
        try:
            values = ast.literal_eval(self.target_defaults or "{}")
        except (ValueError, SyntaxError, MemoryError, RecursionError) as exc:
            raise ValidationError(
                self.env._("Default values must be a dict literal.")
            ) from exc
        if not isinstance(values, dict):
            raise ValidationError(self.env._("Default values must be a dict literal."))
        for name, value in values.items():
            field = model._fields.get(name) if isinstance(name, str) else None
            if (
                not field
                or name in SKIP_FIELDS
                or not field.store
                or (field.compute and field.readonly)
                or field.type in ("one2many", "many2many", "binary")
                or not isinstance(value, SCALARS)
            ):
                raise ValidationError(
                    self.env._(
                        "%(field)s cannot be set on %(model)s.",
                        field=name,
                        model=model._name,
                    )
                )
        return values

    def _voiceml_record_values(self, company, partner, name):
        """The model and creation values for a record of the target model.

        Runs in the caller's environment, so the create itself is ACL-checked
        for interactive users and elevated for webhook paths.
        """
        model = self.env[self.target_model_id.model]
        values = self._voiceml_target_defaults()
        if "company_id" in model._fields:
            values["company_id"] = company.id
        link = self._voiceml_partner_link(model._fields)
        if partner and link:
            values.setdefault(link, partner.id)
        if "name" in model._fields and "name" not in values:
            values["name"] = name
        return model, values

    def _voiceml_make_record(self, company, partner, name):
        """Create the target record, elevated; for webhook paths."""
        model, values = self.sudo()._voiceml_record_values(company, partner, name)
        # in the call's company: defaults and sequences read env.company
        model = model.with_company(company)
        owner = (
            self.user_id
            if "user_id" in self._fields
            and self._fields["user_id"].comodel_name == "res.users"
            else None
        )
        return model.create(self._voiceml_owner(model, values, owner))

    @api.model
    def _voiceml_owner(self, model, values, owner=None):
        """The values with the record's owner chosen, when the defaults do not.

        A record made for a webhook or an agent is created by a technical user,
        which a field defaulting to the current user (a lead's salesperson) would
        otherwise take: ``owner``, or nobody.
        """
        field = model._fields.get("user_id")
        if (
            field
            and field.type == "many2one"
            and field.comodel_name == "res.users"
            and not field.required
            and "user_id" not in values
        ):
            values["user_id"] = owner.id if owner else False
        return values

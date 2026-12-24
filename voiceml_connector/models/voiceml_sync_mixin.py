"""Records that mirror a resource of the provider's account."""

import re
from contextlib import suppress
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import voiceml

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from ..tools import client, profile

PAGE_SIZE = 100
MAX_PAGES = 1000


class VoiceMLSyncMixin(models.AbstractModel):
    """The provider is the source of truth, and Odoo a remote control for it.

    A change made in Odoo is sent when it is made, inside its transaction: when
    the provider refuses it, the transaction is rolled back and nothing changed
    here. Loading makes Odoo's records those of the provider, and sends nothing.

    A kind of resource sets the attributes below and says where it lives with
    ``_voiceml_resource``.
    """

    _name = "voiceml.sync.mixin"
    _description = "VoiceML Synced Resource"
    _check_company_auto = True

    _voiceml_prefix = ""  # of the resource's SID
    _voiceml_items = ""  # the member of a list page that holds the resources
    _voiceml_map = {}  # {Odoo field: the SDK's name}
    _voiceml_fixed = ()  # fields the provider takes at creation only
    _voiceml_voice = False  # whether it is one of the v1 Voice resources
    _voiceml_children = ()  # one2many fields whose records are created with this one
    _voiceml_parent = None  # the field of the resource this one belongs to
    # fields that are read and sent with requests of their own: see
    # _voiceml_read_extras and _voiceml_send_extras
    _voiceml_extras = ()

    sid = fields.Char("SID", readonly=True, copy=False, index=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company, index=True
    )

    _sid_uniq = models.Constraint(
        "UNIQUE (company_id, sid)", "This resource is already loaded."
    )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        """The SDK's resource, with ``list``, ``create``, ``update`` and ``delete``."""
        raise NotImplementedError

    def _voiceml_profile(self):
        company = self.company_id.sudo() or self.env.company.sudo()
        return profile.get(self.env, company.voiceml_provider)

    # from the provider

    @api.model
    def _voiceml_pages(self, resource, items=None):
        """Every item of a listing, found in the member ``items`` of a page.

        The v1 and the 2010 pages name the next one differently, and both as a URL
        whose query is all that matters.
        """
        items = items or self._voiceml_items
        page = resource.list(page_size=PAGE_SIZE)
        for _number in range(MAX_PAGES):
            for item in getattr(page, items):
                # a member the SDK's page does not declare comes as it was sent
                yield SimpleNamespace(**item) if isinstance(item, dict) else item
            meta = getattr(page, "meta", None)
            url = meta.next_page_url if meta else getattr(page, "next_page_uri", None)
            if not url:
                return
            query = parse_qs(urlsplit(url).query)
            page = resource.list(
                page=int(query.get("Page", ["0"])[0]),
                page_size=PAGE_SIZE,
                page_token=query.get("PageToken", [None])[0],
            )
        # what was read is not everything: records must not be removed by it
        raise UserError(self.env._("The provider's list does not end."))

    @api.model
    def _voiceml_choice(self, name, value):
        """The option of the selection ``name`` that the provider calls ``value``."""
        options = self._fields[name].get_values(self.env)
        return {key.lower(): key for key in options}.get(
            str(value or "").lower(), False
        )

    @api.model
    def _voiceml_values(self, item, links):
        """Odoo's values for the provider's ``item``."""
        values = {}
        for name, remote in self._voiceml_map.items():
            field, value = self._fields[name], getattr(item, remote, None)
            if field.type == "many2one":
                value = links[name].get(value, False)
            elif field.type == "selection":
                value = self._voiceml_choice(name, value)
            elif field.type == "boolean":
                value = bool(value)
            elif field.type == "integer":
                value = int(value or 0)
            else:
                value = value or False
            values[name] = value
        for name, value in values.items():
            field = self._fields[name]
            if field.required and field.type == "char" and not value:
                # the provider may leave a name empty that Odoo requires
                values[name] = self._voiceml_unnamed(item, values, name)
        return values

    @api.model
    def _voiceml_unnamed(self, item, values, name):
        """What Odoo stores in the required ``name`` the provider left empty."""
        return getattr(item, "sid", None) or "-"

    @api.model
    def _voiceml_read_extras(self, sdk, sid, links):
        """Odoo's values for the fields in ``_voiceml_extras``, asked for apart.

        A many2many is a list of ids.
        """
        return {}

    @api.model
    def _voiceml_load(self, company, sdk):
        """Make the company's records the provider's; (added, changed, removed)."""
        Kind = self.with_company(company).with_context(
            voiceml_sync=True, active_test=False
        )
        mine = [("company_id", "=", company.id)]
        links = {
            name: {
                record.sid: record.id
                for record in Kind.env[field.comodel_name].search(mine)
            }
            for name, field in self._fields.items()
            if name in (*self._voiceml_map, *self._voiceml_extras)
            and field.type in ("many2one", "many2many")
        }
        if self._voiceml_parent:
            parents = Kind.env[self._fields[self._voiceml_parent].comodel_name].search(
                mine
            )
            sources = [
                (parent.sid, {self._voiceml_parent: parent.id}) for parent in parents
            ]
        else:
            sources = [(None, {})]
        sid = re.compile(rf"{self._voiceml_prefix}[0-9A-Za-z]{{32}}")
        remote = {}
        for parent_sid, belongs in sources:
            for item in self._voiceml_pages(Kind._voiceml_resource(sdk, parent_sid)):
                if sid.fullmatch(item.sid or ""):
                    remote[item.sid] = {
                        **Kind._voiceml_values(item, links),
                        **Kind._voiceml_read_extras(sdk, item.sid, links),
                        **belongs,
                    }
        # everything was read: only now is anything written
        local = Kind.search(mine)
        gone = local.filtered(lambda record: record.sid not in remote)
        kept = {record.sid: record for record in local - gone}
        removed = len(gone)
        Kind._voiceml_let_go(company, gone)
        gone.unlink()
        changed = 0
        for key, record in kept.items():
            values = {
                name: value
                for name, value in remote[key].items()
                if not record._voiceml_holds(name, value)
            }
            if values:
                record.write(Kind._voiceml_commands(values))
                changed += 1
        new = [
            {**Kind._voiceml_commands(values), "sid": key, "company_id": company.id}
            for key, values in remote.items()
            if key not in kept
        ]
        Kind.create(new)
        return len(new), changed, removed

    @api.model
    def _voiceml_let_go(self, company, gone):
        """Clear the links that forbid to remove ``gone``.

        The kinds that point at this one are loaded after it, and get what they
        point at now; until then they would hold on to what no longer exists.
        """
        for kind in company._voiceml_sip_kinds() if gone else ():
            for name, field in self.env[kind]._fields.items():
                if (
                    field.type == "many2one"
                    and field.comodel_name == self._name
                    and field.ondelete == "restrict"
                ):
                    self.env[kind].search([(name, "in", gone.ids)]).write({name: False})

    def _voiceml_holds(self, name, value):
        """Whether the field already has the ``value`` that was loaded."""
        field = self._fields[name]
        if field.type == "many2many":
            return set(self[name].ids) == set(value)
        return field.convert_to_write(self[name], self) == value

    @api.model
    def _voiceml_commands(self, values):
        return {
            name: [Command.set(value)]
            if self._fields[name].type == "many2many"
            else value
            for name, value in values.items()
        }

    def action_voiceml_load(self):
        """The button above a list."""
        return self.env.company.action_voiceml_load_sip()

    # to the provider

    def _voiceml_params(self, names, creating=False):
        """The SDK's arguments for the fields ``names``."""
        self.ensure_one()
        params = {}
        for name in names:
            field, value = self._fields[name], self[name]
            if field.type == "many2one":
                value = value.sid
            if field.type in ("char", "many2one"):
                value = value or ("" if not creating else None)  # "" clears it
            elif field.type == "selection":
                value = value or None
            if value is not None:
                params[self._voiceml_map[name]] = value
        return params

    def _voiceml_parent_sid(self):
        self.ensure_one()
        return self[self._voiceml_parent].sid if self._voiceml_parent else None

    def _voiceml_create_remote(self, sdk):
        """Create the resource and return the provider's answer."""
        return self._voiceml_resource(sdk, self._voiceml_parent_sid()).create(
            **self._voiceml_params(self._voiceml_map, creating=True)
        )

    def _voiceml_update_remote(self, sdk, names):
        """Send the fields ``names``; False when the provider has none of them."""
        params = self._voiceml_params(names)
        if params:
            self._voiceml_resource(sdk, self._voiceml_parent_sid()).update(
                self.sid, **params
            )
        return bool(params)

    def _voiceml_send_extras(self, sdk, old):
        """Send the fields of ``_voiceml_extras`` that ``old`` has other values for.

        Yields after each request the provider accepted.
        """
        yield from ()

    @api.model
    def _voiceml_push(self, jobs):
        """Run ``jobs``, a list of (company, function of the SDK's client).

        A job yields after each request the provider accepted.
        """
        done = 0
        try:
            for company in {company for company, _job in jobs}:
                with client.client(company, voice=self._voiceml_voice) as sdk:
                    for owner, job in jobs:
                        if owner == company:
                            for _accepted in job(sdk):
                                done += 1
        except UserError as exc:
            if not done:
                raise
            # the provider has no transactions: say what Odoo now shows wrongly
            raise UserError(
                self.env._(
                    "%(error)s\n\nThe provider had already made %(count)s of the "
                    "changes. Load the SIP configuration to see them here.",
                    error=exc.args[0],
                    count=done,
                )
            ) from exc

    def _voiceml_silent(self):
        """Whether the write comes from the provider, and is not sent back."""
        return bool(self.env.context.get("voiceml_sync"))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if records and not self._voiceml_silent():
            # constraints first: the provider is not asked for what Odoo refuses
            records.flush_recordset()

            self._voiceml_push(
                [
                    (record.company_id, record._voiceml_create_job)
                    for record in records
                    # one made together with its parent is sent by the parent
                    if not record._voiceml_waits()
                ]
            )
        return records

    def _voiceml_waits(self):
        """Whether the record points at one the provider does not have yet."""
        self.ensure_one()
        return any(
            self._fields[name].type == "many2one" and self[name] and not self[name].sid
            for name in filter(None, (*self._voiceml_map, self._voiceml_parent))
        )

    def _voiceml_create_job(self, sdk):
        """Send a new record, with all that was entered with it, or none of it."""
        sid = self._voiceml_create_remote(sdk).sid
        if not sid:
            raise UserError(self.env._("The provider returned no SID."))
        self.with_context(voiceml_sync=True).sid = sid
        blank = self.new({"company_id": self.company_id.id})
        old = {name: blank[name] for name in self._voiceml_extras}
        try:
            for _accepted in self._voiceml_send_extras(sdk, old):
                pass
            for name in self._voiceml_children:
                for child in self[name].filtered(lambda item: not item.sid):
                    for _accepted in child._voiceml_create_job(sdk):
                        pass
        except Exception as exc:
            # not half a resource: take back the one just made, whatever failed
            try:
                self._voiceml_resource(sdk, self._voiceml_parent_sid()).delete(sid)
            except Exception:  # noqa: BLE001 - what to say is the first failure
                error = exc.args[0] if isinstance(exc, UserError) else str(exc)
                raise UserError(
                    self.env._(
                        "%(error)s\n\nThe provider had already made %(count)s of "
                        "the changes. Load the SIP configuration to see them here.",
                        error=error,
                        count=1,
                    )
                ) from exc
            raise
        yield

    def write(self, vals):
        if self._voiceml_silent():
            return super().write(vals)
        watched = [
            name for name in (*self._voiceml_map, *self._voiceml_extras) if name in vals
        ]
        fixed = {"company_id", self._voiceml_parent, *self._voiceml_fixed} & set(vals)
        before = {
            record: {name: record[name] for name in (*watched, *fixed)}
            for record in self
        }
        result = super().write(vals)
        jobs = []
        for record, old in before.items():
            if any(record[name] != old[name] for name in fixed):
                raise UserError(
                    self.env._(
                        "This cannot be changed at the provider. Create a new "
                        "record instead, and delete this one."
                    )
                )
            changed = {name: old[name] for name in watched if record[name] != old[name]}
            # one without a SID is being created, and is sent whole after this
            if changed and record.sid:
                jobs.append((record.company_id, record._voiceml_change_job(changed)))
        if jobs:
            self.flush_recordset()
            self._voiceml_push(jobs)
        return result

    def _voiceml_change_job(self, old):
        def run(sdk):
            names = [name for name in old if name in self._voiceml_map]
            if names and self._voiceml_update_remote(sdk, names):
                yield
            extras = {name: old[name] for name in old if name in self._voiceml_extras}
            if extras:
                yield from self._voiceml_send_extras(sdk, extras)

        return run

    def unlink(self):
        if self._voiceml_silent():
            return super().unlink()
        targets = [
            (record.company_id, record.sid, record._voiceml_parent_sid())
            for record in self
            if record.sid
        ]
        result = super().unlink()

        def job(sid, parent_sid):
            def run(sdk):
                # it may have been deleted there already
                with suppress(voiceml.NotFoundError, voiceml.GoneError):
                    self._voiceml_resource(sdk, parent_sid).delete(sid)
                yield

            return run

        self._voiceml_push(
            [(company, job(sid, parent)) for company, sid, parent in targets]
        )
        return result

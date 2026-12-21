from odoo import api, fields, models


class VoiceMLSipSync(models.Model):
    """How the latest load of each kind of SIP resource went, per company."""

    _name = "voiceml.sip.sync"
    _description = "VoiceML SIP Sync Report"
    _order = "company_id, sequence, id"

    company_id = fields.Many2one(
        "res.company", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer()
    kind = fields.Char(required=True)
    name = fields.Char("Resource", compute="_compute_name")
    last_run = fields.Datetime(required=True)
    last_success = fields.Datetime()
    added = fields.Integer()
    changed = fields.Integer()
    removed = fields.Integer()
    error = fields.Text()

    _kind_uniq = models.Constraint(
        "UNIQUE (company_id, kind)", "Each kind has one line per company."
    )

    @api.depends("kind")
    def _compute_name(self):
        Model = self.env["ir.model"].sudo()
        for line in self:
            name = Model._get(line.kind).name or line.kind
            line.name = name.removeprefix("VoiceML ")

    @api.model
    def _note(self, company, kind, sequence, counts, error):
        """Write the line of ``kind``; ``counts`` are added, changed and removed."""
        now = fields.Datetime.now()
        added, changed, removed = counts
        values = {
            "sequence": sequence,
            "last_run": now,
            "added": added,
            "changed": changed,
            "removed": removed,
            "error": error,
        }
        if not error:
            values["last_success"] = now
        line = self.search([("company_id", "=", company.id), ("kind", "=", kind)])
        if not line:
            return self.create({**values, "company_id": company.id, "kind": kind})
        line.write(values)
        return line

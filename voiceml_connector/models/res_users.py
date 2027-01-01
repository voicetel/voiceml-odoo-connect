import base64
import binascii
import hashlib
import re
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import html2plaintext

from ..tools import media as media_tools
from ..tools.sms_api import VOICEML_SMS_CONTEXT_KEYS
from .voiceml_number import E164
from .voiceml_phone import CHECK

# colleagues the panel lists for one search
MAX_COLLEAGUES = 15
# calls the panel's recent list shows at most
MAX_RECENT = 100
# how long the token of a call check lives, in seconds
CHECK_TTL = 300
# the panel's conversations: how many, how many messages each, and how far
# back the messages are read to find them
MAX_THREADS = 30
MAX_THREAD_MESSAGES = 50
THREAD_SCAN = 500
MAX_SMS_BODY = 1600
# the number card: how much history, and the business records it counts when
# their app is installed, by the field that names the contact
CARD_HISTORY = 12
CARD_MODELS = [
    ("crm.lead", "partner_id"),
    ("sale.order", "partner_id"),
    ("purchase.order", "partner_id"),
    ("helpdesk.ticket", "partner_id"),
    ("project.task", "partner_id"),
    ("repair.order", "partner_id"),
]
# a call logged by hand: what became of it, and its longest duration
LOGGED_RESULTS = ["answered", "no_answer", "busy", "voicemail"]
MAX_LOGGED_MINUTES = 600
MAX_NOTE = 2000
MAX_ACTIVITIES = 50
# a call still in progress after this long is not taken to be one any more
CALL_WINDOW = timedelta(hours=4)
# how long the panel's Do Not Disturb lasts, in minutes, at most a day
MAX_DND = 24 * 60
IDENTITY = re.compile(r"^(?:client:)?odoo_([0-9a-f]{16})_([0-9]{1,9})_([0-9]{1,9})$")
# A user's own phone and call preferences: theirs and the VoiceML administrators'.
# Odoo 20 restricts fields per model, not per record, so a reader is checked here
PRIVATE_FIELDS = frozenset(
    {
        "voiceml_phone",
        "voiceml_greeting",
        "voiceml_dnd_until",
        "voiceml_screen",
        "voiceml_ring_timeout",
        "voiceml_caller_id_id",
    }
)


class ResUsers(models.Model):
    _inherit = "res.users"

    def _read_format(self, fnames, load="_classic_read"):
        self._voiceml_check_private(fnames)
        return super()._read_format(fnames, load)

    def _voiceml_check_private(self, fnames):
        """Colleagues do not read a user's VoiceML phone and call preferences."""
        if self.env.su or not PRIVATE_FIELDS.intersection(fnames or ()):
            return
        if self.env.user.has_group("voiceml_connector.group_voiceml_admin"):
            return
        if any(user.id != self.env.uid for user in self):
            raise AccessError(
                self.env._("Only the user and VoiceML administrators may read this.")
            )

    voiceml_phone = fields.Char(
        "VoiceML Phone",
        user_writeable=True,
        help="Your own phone, in E.164 form.",
    )
    voiceml_ring_browser = fields.Boolean(
        "Ring Browser Phone",
        company_dependent=True,
        copy=False,
        groups="voiceml_connector.group_voiceml_admin",
        help="Ring this user's browser phone for calls to them, alongside their "
        "VoiceML Phone when they have one.",
    )
    # where the SIP phone before 19.0.2.0.0 kept this user's favorites in the
    # browser, a key a line; set by the upgrade, so each browser moves its own
    voiceml_phone_favorites_from = fields.Text(copy=False, groups="base.group_system")
    voiceml_extension_ids = fields.One2many(
        "voiceml.sip.credential",
        "user_id",
        "Extensions",
        groups="voiceml_connector.group_voiceml_admin",
    )
    voiceml_extension_id = fields.Many2one(
        "voiceml.sip.credential",
        "Extension",
        domain="[('id', 'in', voiceml_extension_ids)]",
        groups="voiceml_connector.group_voiceml_admin",
        user_writeable=True,
        help="The extension to ring in addition to this user's phone and browser.",
    )
    voiceml_ring_timeout = fields.Integer(
        "Ring Timeout", default=20, user_writeable=True
    )
    voiceml_caller_id_id = fields.Many2one(
        "voiceml.caller.id",
        "Outgoing Caller ID",
        user_writeable=True,
        domain="[('state', '=', 'validated'), ('company_id', 'in', company_ids)]",
    )
    voiceml_greeting = fields.Text("Voicemail Greeting", user_writeable=True)
    voiceml_dnd_until = fields.Datetime(
        "Do Not Disturb Until",
        copy=False,
        user_writeable=True,
        help="Until then nothing rings you: calls to you go to your voicemail; "
        "ring groups, transfers, agent handoffs and colleagues' calls pass you by.",
    )
    voiceml_screen = fields.Boolean(
        "Screen Calls",
        default=True,
        user_writeable=True,
        help="Hear who is calling and press 1 to accept, so your mobile's "
        "voicemail never takes the call.",
    )

    @api.onchange("voiceml_phone")
    def _onchange_voiceml_phone(self):
        if self.voiceml_phone:
            self.voiceml_phone = (
                self._phone_format(number=self.voiceml_phone) or self.voiceml_phone
            )

    @api.constrains("voiceml_phone", "voiceml_ring_timeout")
    def _check_voiceml(self):
        for user in self:
            if user.voiceml_phone and not E164.fullmatch(user.voiceml_phone):
                raise ValidationError(
                    self.env._("Use an E.164 number, such as +15005550006.")
                )
            if not 5 <= user.voiceml_ring_timeout <= 600:
                raise ValidationError(
                    self.env._("The ring timeout is 5 to 600 seconds.")
                )

    @api.constrains("voiceml_caller_id_id")
    def _check_voiceml_caller_id(self):
        # users write this field on themselves: the view domain is not enough
        for user in self.sudo():
            caller_id = user.voiceml_caller_id_id
            if caller_id and (
                caller_id.state != "validated"
                or caller_id.company_id not in user.company_ids
            ):
                raise ValidationError(
                    self.env._("Choose a validated caller ID of one of your companies.")
                )

    @api.model
    def voiceml_dial_number(self, number, origin=False):
        """What the browser phone dials for ``number``, or False.

        An E.164 number, formatted like click-to-call does: in the country of the
        record it is dialed from (``origin``, ``[model, id]``), else the company's.
        """
        if not self.env.user.has_group(
            "voiceml_connector.group_voiceml_user"
        ) or not isinstance(number, str):
            return False
        calls = self.env["voiceml.call"]
        record = calls._voiceml_origin_record(origin, self.env.user) if origin else None
        destination = calls._voiceml_origin_format(number, record)
        return destination if destination and E164.fullmatch(destination) else False

    @api.model
    def voiceml_phone_registration(self):
        """The current user's browser phone: which SDK, a token, the held call.

        Empty for a user who may not have a phone; without a token when the
        company has not set the phone up.
        """
        user = self.env.user
        if not (
            user._is_internal()
            and user.has_group("voiceml_connector.group_voiceml_user")
        ):
            return {}
        company = self.env.company
        # practice needs no provider: every VoiceML user may have it
        answer = {
            "sdk": company.sudo().voiceml_provider,
            "practice": True,
            # the user's own phone, which may place their calls by callback instead
            "own_phone": bool(user.sudo().voiceml_phone),
        }
        if not company._voiceml_phone_ready():
            return answer
        answer["token"] = company._voiceml_phone_token(
            user._voiceml_phone_identity(company)
        )
        answer["held"] = self.env["voiceml.phone.call"].sudo()._held_for(user, company)
        answer["recording"] = company.sudo().voiceml_browser_recording or "off"
        answer["video"] = company._voiceml_phone_video()
        answer["park_slots"] = company.sudo().voiceml_park_slots
        answer["conference_invite"] = (
            self.env["voiceml.phone.call"].sudo()._conference_invite_for(user, company)
        )
        answer["queues"] = self.voiceml_phone_queues()
        legacy = user.sudo().voiceml_phone_favorites_from
        if legacy:
            answer["favorites_from"] = legacy.splitlines()
        if user._voiceml_dnd():
            answer["dnd_until"] = fields.Datetime.to_string(user.voiceml_dnd_until)
        return answer

    @api.model
    def voiceml_phone_check(self):
        """A short-lived token for one test call, or False without a phone.

        The token carries the call's single-use ticket, for the SDK's check
        places its call without parameters. Its identity is not the user's: the
        check's own device declines what rings it when it ends.
        """
        user = self.env["voiceml.call"]._voiceml_phone_user()
        company = self.env.company
        if not company._voiceml_phone_ready():
            return False
        ticket = self.env["voiceml.phone.call"].sudo()._issue_check(company, user)
        return {
            "token": company._voiceml_phone_token(
                user._voiceml_phone_identity(company) + CHECK,
                params={"Ticket": ticket},
                ttl=CHECK_TTL,
            )
        }

    @api.model
    def voiceml_phone_held(self):
        """The current user's call on hold in this company, or False."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return False
        return self.env["voiceml.phone.call"].sudo()._held_for(user, self.env.company)

    # conversations: texts to and from a number, as the panel shows them

    @api.model
    def _voiceml_phone_tell(self, company, kind, payload):
        """Tell every browser phone user of ``company`` that ``kind`` changed."""
        users = self.sudo().search(
            [
                ("share", "=", False),
                ("company_ids", "in", company.id),
                # all_group_ids: an administrator has the group by implication
                (
                    "all_group_ids",
                    "in",
                    self.env.ref("voiceml_connector.group_voiceml_user").id,
                ),
            ]
        )
        for recipient in users:
            self.env["bus.bus"].sudo()._sendone(recipient, kind, payload)

    @api.model
    def _voiceml_sms_messages(self, number=None, limit=THREAD_SCAN):
        """The texts of this company the current user may read, newest first."""
        Message = self.env["mail.message"]
        # the access-checked search of mail.message does not flush what it reads
        Message.flush_model(["voiceml_sms_number", "voiceml_sms_inbound"])
        messages = Message.search(
            [
                ("voiceml_sms_number", "!=", False),
                ("message_type", "=", "sms"),
                ("record_company_id", "in", [self.env.company.id, False]),
            ],
            order="id desc",
            limit=THREAD_SCAN,
        )
        if number:
            messages = messages.filtered(
                lambda message: message.voiceml_sms_number == number
            )
        return messages[:limit]

    @api.model
    def _voiceml_sms_name(self, number):
        """The name of the one contact with ``number`` the user may read."""
        partners = self.env["res.partner"].search(
            [
                ("phone_sanitized", "=", number),
                ("company_id", "in", [False, self.env.company.id]),
            ],
            limit=2,
        )
        return (
            (partners.display_name, partners.id) if len(partners) == 1 else ("", False)
        )

    @api.model
    def voiceml_phone_threads(self):
        """The user's conversations, newest first, with what is unread in each."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        latest = {}
        received = {}
        for message in self._voiceml_sms_messages():
            number = message.voiceml_sms_number
            if number not in latest:
                if len(latest) >= MAX_THREADS:
                    continue
                latest[number] = message
            if message.voiceml_sms_inbound:
                received.setdefault(number, []).append(message.id)
        marks = (
            self.env["voiceml.sms.read"].sudo()._marks(user, self.env.company, latest)
        )
        threads = []
        for number, message in latest.items():
            name, partner_id = self._voiceml_sms_name(number)
            seen = marks.get(number, 0)
            threads.append(
                {
                    "number": number,
                    "name": name,
                    "partner_id": partner_id,
                    "last": html2plaintext(message.body or "")[:120],
                    "date": fields.Datetime.to_string(message.date),
                    "inbound": message.voiceml_sms_inbound,
                    "unread": len([i for i in received.get(number, []) if i > seen]),
                }
            )
        return threads

    @api.model
    def voiceml_phone_unread(self):
        """How many texts the user has not read, all conversations together."""
        return sum(thread["unread"] for thread in self.voiceml_phone_threads())

    def _voiceml_sms_target(self, number):
        """Where a text to ``number`` is posted: the conversation's last record.

        Else the one contact with the number, else a new contact named after
        it, as an inbound text from an unknown number makes one.
        """
        company = self.env.company
        for message in self._voiceml_sms_messages(number, limit=MAX_THREAD_MESSAGES):
            if message.model and message.res_id and message.model in self.env:
                record = self.env[message.model].browse(message.res_id).exists()
                if not record or not hasattr(record, "_message_sms"):
                    continue
                # a record since moved to another company is not this panel's:
                # the text would go out from that company's number
                if "company_id" in record._fields and record.company_id not in (
                    company,
                    self.env["res.company"],
                ):
                    continue
                return record
        partners = self.env["res.partner"].search(
            [
                ("phone_sanitized", "=", number),
                ("company_id", "in", [False, self.env.company.id]),
            ],
            limit=2,
        )
        if len(partners) == 1:
            return partners
        return self.env["res.partner"].create(
            {"name": number, "phone": number, "company_id": self.env.company.id}
        )

    def _voiceml_panel_attachments(self, messages):
        """Attachment metadata the current user may read, grouped by message."""
        ids = set(messages.mapped("attachment_ids").ids)
        accessible = (
            self.env["ir.attachment"].search([("id", "in", list(ids))])
            if ids
            else self.env["ir.attachment"]
        )
        result = {}
        for message in messages:
            result[message.id] = []
            for attachment in message.attachment_ids:
                if attachment not in accessible:
                    continue
                if attachment.res_model and attachment.res_id:
                    if attachment.res_model not in self.env:
                        continue
                    record = (
                        self.env[attachment.res_model]
                        .browse(attachment.res_id)
                        .exists()
                    )
                    if not record or not record.has_access("read"):
                        continue
                mimetype = attachment.mimetype or ""
                image = mimetype.startswith("image/")
                result[message.id].append(
                    {
                        "id": attachment.id,
                        "name": attachment.name or "",
                        "mimetype": mimetype,
                        "image": image,
                        "url": (
                            f"/web/image/{attachment.id}"
                            if image
                            else f"/web/content/{attachment.id}?download=true"
                        ),
                    }
                )
        return result

    @api.model
    def voiceml_phone_thread(self, number):
        """The conversation with ``number``, oldest first; it is read from now."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return False
        number = self.env["voiceml.call"]._voiceml_destination(number)
        messages = self._voiceml_sms_messages(number, limit=MAX_THREAD_MESSAGES)
        if messages:
            self.env["voiceml.sms.read"].sudo()._mark(
                user, self.env.company, number, messages[0].id
            )
        name, partner_id = self._voiceml_sms_name(number)
        panel_attachments = self._voiceml_panel_attachments(messages)
        return {
            "number": number,
            "name": name,
            "partner_id": partner_id,
            "messages": [
                {
                    "id": message.id,
                    "body": html2plaintext(message.body or ""),
                    "date": fields.Datetime.to_string(message.date),
                    "inbound": message.voiceml_sms_inbound,
                    "author": message.author_id.name or "",
                    "record": message.record_name or "",
                    "attachments": panel_attachments[message.id],
                }
                for message in reversed(messages)
            ],
        }

    def _voiceml_panel_media(self, attachments, user, company):
        """Create user-owned attachments from validated base64 panel payloads."""
        if not attachments:
            return self.env["ir.attachment"], self.env["ir.attachment"]
        if (
            not isinstance(attachments, list)
            or len(attachments) > media_tools.MAX_MEDIA_COUNT
        ):
            raise UserError(
                self.env._(
                    "A picture message can carry at most %s files.",
                    media_tools.MAX_MEDIA_COUNT,
                )
            )
        existing = self.env["ir.attachment"]
        vals = []
        total = 0
        for item in attachments:
            if isinstance(item, int) and not isinstance(item, bool):
                existing |= self.env["ir.attachment"].with_user(user).browse(item)
                continue
            if not isinstance(item, dict):
                raise UserError(self.env._("An attached file is invalid."))
            name = str(item.get("name") or "").strip()[:128] or "attachment"
            declared = item.get("mimetype")
            mimetype = media_tools.resolved_mimetype(name, declared)
            if not mimetype:
                raise UserError(
                    self.env._("This file type cannot be sent as a picture message.")
                )
            data = item.get("data")
            if not isinstance(data, str) or len(data) > 6_700_000:
                raise UserError(
                    self.env._("A picture message can carry at most 5 MB of media.")
                )
            try:
                content = base64.b64decode(data, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise UserError(self.env._("An attached file is invalid.")) from exc
            if not content:
                raise UserError(self.env._("An attached file is empty."))
            total += len(content)
            if total > media_tools.MAX_MEDIA_BYTES:
                raise UserError(
                    self.env._("A picture message can carry at most 5 MB of media.")
                )
            vals.append(
                {
                    "name": name,
                    "raw": content,
                    "mimetype": mimetype,
                    "type": "binary",
                    "company_id": company.id,
                }
            )
        created = (
            self.env["ir.attachment"].create(vals)
            if vals
            else self.env["ir.attachment"]
        )
        return existing | created, created

    @api.model
    def voiceml_phone_text(self, number, body, attachments=None):
        """Text or send pictures to ``number`` from the panel."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            raise UserError(self.env._("Only VoiceML users can send texts."))
        company = self.env.company
        if company.id not in user._get_company_ids():
            raise UserError(self.env._("Unknown company."))
        number = self.env["voiceml.call"]._voiceml_destination(number)
        body = body.strip() if isinstance(body, str) else ""
        if attachments and not company.sudo().voiceml_sms:
            raise UserError(
                self.env._(
                    "Attachments need Send SMS via the Voice Provider for this company."
                )
            )
        media, created = self._voiceml_panel_media(attachments, user, company)
        if media:
            media = self.env["sms.sms"]._voiceml_checked_media(media, user, company)
        if not body and not media:
            raise UserError(self.env._("Write the text first."))
        if len(body) > MAX_SMS_BODY:
            raise UserError(
                self.env._("A text has at most %s characters.", MAX_SMS_BODY)
            )
        target = self._voiceml_sms_target(number)
        # Strip any caller-supplied media or defer flags even when this send
        # carries no media of its own.
        context = {
            key: value
            for key, value in self.env.context.items()
            if key not in VOICEML_SMS_CONTEXT_KEYS
            and key != "default_voiceml_number_id"
        }
        if media:
            context.update(
                {
                    "voiceml_attachment_ids": media.ids,
                    "voiceml_defer_mms": True,
                    "voiceml_company_id": company.id,
                }
            )
        sender_env = target.with_env(target.env(context=context))
        message = sender_env._message_sms(
            body,
            subtype_id=self.env["ir.model.data"]._xmlid_to_res_id("mail.mt_comment"),
            partner_ids=[],
            sms_numbers=[number],
        )
        if media:
            self.env["sms.sms"]._voiceml_link_message_attachments(
                message, media, user, company
            )
        if created and message:
            created.sudo().unlink()
        # its notification is made just before the commit: the conversation
        # takes it now
        message.sudo().voiceml_sms_number = number
        self.env["voiceml.sms.read"].sudo()._mark(user, company, number, message.id)
        return self.voiceml_phone_thread(number)

    @api.model
    def voiceml_phone_queues(self):
        """The current agent's queues and their waiting callers."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        queues = (
            self.env["voiceml.queue"]
            .sudo()
            .search(
                [
                    ("company_id", "=", self.env.company.id),
                    ("active", "=", True),
                    ("agent_ids", "in", user.id),
                ]
            )
        )
        return [queue._panel_data(user) for queue in queues]

    @api.model
    def voiceml_phone_parked(self):
        """The company's parking slots: who is parked in each, if anyone."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        return self.env["voiceml.phone.call"].sudo()._slots(self.env.company, user)

    def _voiceml_phone_identity(self, company=None):
        """The client address of this user in ``company``, else the current one.

        It names the database too, so two databases on one account never ring
        each other's users. It is also the name of the user's hold queue.
        """
        user = self.ensure_one()
        return f"{self._voiceml_phone_namespace(company)}_{user.id}"

    @api.model
    def _voiceml_phone_namespace(self, company=None):
        """What names this database's company on the account: identities, queues."""
        company = company or self.env.company
        namespace = hashlib.sha256(
            self.env["ir.config_parameter"].sudo().get_str("database.uuid").encode()
        ).hexdigest()[:16]
        return f"odoo_{namespace}_{company.id}"

    def _voiceml_dnd(self):
        """Whether the user asked not to be disturbed, right now."""
        self.ensure_one()
        return bool(
            self.voiceml_dnd_until and self.voiceml_dnd_until > fields.Datetime.now()
        )

    def _voiceml_eligible(self, company):
        """Whether this user may be routed calls in ``company`` at all.

        A number, ring group or queue can outlive the user's archival or
        company membership, so routing checks this at call time.
        """
        self.ensure_one()
        return bool(self.active and not self.share and company in self.company_ids)

    def _voiceml_extension(self, company):
        """The preferred callable extension of this user, if any."""
        self.ensure_one()
        credentials = self.sudo().voiceml_extension_ids.filtered(
            lambda credential: credential.company_id == company
            and credential._voiceml_sip_uri(company)
        )
        chosen = self.sudo().voiceml_extension_id
        if chosen:
            return (
                chosen if chosen in credentials else self.env["voiceml.sip.credential"]
            )
        # With several extensions, an explicit choice is required; with one,
        # there is no ambiguity about which device should ring.
        return (
            credentials[:1]
            if len(credentials) == 1
            else self.env["voiceml.sip.credential"]
        )

    def _voiceml_reachable(self, company):
        """Whether a call can ring this user in ``company``: phone, browser or
        extension."""
        self.ensure_one()
        return bool(
            self._voiceml_eligible(company)
            and not self._voiceml_dnd()
            and (
                self.voiceml_phone
                or self._voiceml_browser_client(company)
                or self._voiceml_extension(company)
            )
        )

    def _voiceml_browser_client(self, company):
        """The identity to ring for calls to this user, or False."""
        self.ensure_one()
        if (
            self.active
            and not self.share
            and company in self.company_ids
            and self.with_company(company).voiceml_ring_browser
            and self.with_user(self)
            .with_context(allowed_company_ids=[company.id])
            .has_group("voiceml_connector.group_voiceml_user")
            and company._voiceml_phone_ready()
            and not self._voiceml_dnd()
        ):
            return self._voiceml_phone_identity(company)
        return False

    @api.model
    def voiceml_phone_colleagues(self, query="", ids=None):
        """Colleagues for the panel: by name, or the ``ids`` of its favourites.

        Each comes with a status: ``available`` and ``busy`` (on a call) can
        be called or sent a call; ``dnd`` and ``unreachable`` (no phone and no
        browser phone) cannot. ``presence`` is Odoo's, a label only. ``video``
        says whether a video call would ring their browser.
        """
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        company = self.env.company
        query = query.strip()[:64] if isinstance(query, str) else ""
        domain = [
            ("share", "=", False),
            ("company_ids", "in", company.id),
            ("id", "!=", user.id),
            # all_group_ids: an administrator has the group by implication
            (
                "all_group_ids",
                "in",
                self.env.ref("voiceml_connector.group_voiceml_user").id,
            ),
        ]
        if ids is not None:
            ids = (
                [i for i in ids if isinstance(i, int)][:100]
                if isinstance(ids, list)
                else []
            )
            domain.append(("id", "in", ids))
        elif query:
            domain.append(("name", "ilike", query))
        colleagues = self.sudo().search(domain, order="name, id", limit=MAX_COLLEAGUES)
        busy = colleagues._voiceml_on_a_call(company)
        video = company._voiceml_phone_video()
        return [
            {
                "id": colleague.id,
                "name": colleague.name,
                "status": "dnd"
                if colleague._voiceml_dnd()
                else "unreachable"
                if not colleague._voiceml_reachable(company)
                else "busy"
                if colleague in busy
                else "available",
                "presence": colleague.im_status if "im_status" in colleague else "",
                "extension": colleague._voiceml_extension(company).username or False,
                "video": bool(video and colleague._voiceml_browser_client(company)),
            }
            for colleague in colleagues
        ]

    def _voiceml_on_a_call(self, company):
        """Those of these users with a call in progress, as the log knows it."""
        calls = (
            self.env["voiceml.call"]
            .sudo()
            .search_fetch(
                [
                    ("company_id", "=", company.id),
                    ("status", "=", "in-progress"),
                    ("create_date", ">", fields.Datetime.now() - CALL_WINDOW),
                    "|",
                    ("user_id", "in", self.ids),
                    ("peer_user_id", "in", self.ids),
                ],
                ["user_id", "peer_user_id"],
            )
        )
        return (calls.user_id | calls.peer_user_id) & self

    @api.model
    def voiceml_phone_identify(self, identity):
        """The colleague behind a browser identity (client:odoo_...), or False."""
        user = self.env.user
        match = IDENTITY.fullmatch(identity) if isinstance(identity, str) else None
        if not match or not user.has_group("voiceml_connector.group_voiceml_user"):
            return False
        company = self.env.company
        own = user._voiceml_phone_identity(company)
        if match.group(1) != own.split("_")[1] or int(match.group(2)) != company.id:
            return False  # another database or another company
        colleague = self.sudo().browse(int(match.group(3))).exists()
        if not (
            colleague
            and colleague.active
            and not colleague.share
            and company in colleague.company_ids
            and colleague.with_user(colleague)
            .with_context(allowed_company_ids=[company.id])
            .has_group("voiceml_connector.group_voiceml_user")
        ):
            return False
        return {"id": colleague.id, "name": colleague.name}

    @api.model
    def voiceml_phone_dnd(self, minutes=False):
        """Do Not Disturb for ``minutes`` from now (at most a day), or off."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return False
        until = False
        if isinstance(minutes, int) and 0 < minutes <= MAX_DND:
            until = fields.Datetime.now() + timedelta(minutes=minutes)
        user.sudo().voiceml_dnd_until = until
        return fields.Datetime.to_string(until) if until else False

    def _voiceml_transfer_target(self, user_id, company):
        """The colleague ``user_id`` a call may be transferred to, or an error."""
        self.ensure_one()
        target = self.sudo().browse(user_id if isinstance(user_id, int) else 0).exists()
        if not (
            target
            and target != self
            and target.active
            and not target.share
            and company in target.company_ids
            and target.with_user(target)
            .with_context(allowed_company_ids=[company.id])
            .has_group("voiceml_connector.group_voiceml_user")
            and target._voiceml_reachable(company)
        ):
            raise UserError(self.env._("This colleague cannot take a call right now."))
        return target

    @api.model
    def voiceml_phone_recent(self, limit=40):
        """The current user's latest calls in this company, for the panel.

        Each outcome is named from the user's side: a call to them was
        answered, missed, or left a voicemail; one they placed was answered,
        not answered, busy, cancelled or failed.
        """
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        limit = limit if isinstance(limit, int) and 0 < limit <= MAX_RECENT else 40
        calls = self.env["voiceml.call"].search(
            [
                ("company_id", "=", self.env.company.id),
                # the calls the user may read as a VoiceML user (rule_call_own)
                "|",
                "|",
                "|",
                ("user_id", "=", user.id),
                ("handoff_target_id", "=", user.id),
                ("peer_user_id", "=", user.id),
                ("ring_user_ids", "in", user.ids),
            ],
            order="create_date desc, id desc",
            limit=limit,
        )
        return [call._voiceml_recent_line(user) for call in calls]

    # the number card: what Odoo knows of a number, for the user

    @api.model
    def _voiceml_card_related(self, partner, number):
        """The business records of the contact that the user may read, by model."""
        related = []
        for model, field in CARD_MODELS:
            if model not in self.env:
                continue
            Model = self.env[model]
            if not Model.has_access("read") or field not in Model._fields:
                continue
            domain = (
                [(field, "child_of", partner.commercial_partner_id.id)]
                if partner
                else []
            )
            if model == "crm.lead":
                # a lead may have the number without a contact yet
                phone = [("phone_sanitized", "=", number)]
                domain = ["|", *domain, *phone] if domain else phone
            if not domain:
                continue
            count = Model.search_count(domain)
            related.append(
                {
                    "model": model,
                    "label": self.env["ir.model"]._get(model).name,
                    "count": count,
                    "ids": Model.search(domain, limit=2).ids if count else [],
                    "domain": domain,
                    "field": field,
                    "can_create": bool(partner) and Model.has_access("create"),
                }
            )
        return related

    @api.model
    def voiceml_phone_card(self, number):
        """The number card: the contact, recent calls and texts, related records."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return False
        number = self.env["voiceml.call"]._voiceml_destination(number)
        partners = self.env["res.partner"].search(
            [
                ("phone_sanitized", "=", number),
                ("company_id", "in", [False, self.env.company.id]),
            ],
            limit=2,
        )
        partner = partners if len(partners) == 1 else self.env["res.partner"]
        calls = self.env["voiceml.call"].search(
            [
                ("company_id", "=", self.env.company.id),
                "|",
                ("from_number", "=", number),
                ("to_number", "=", number),
            ],
            order="create_date desc, id desc",
            limit=CARD_HISTORY,
        )
        history = [
            {**call._voiceml_recent_line(user), "kind": "call"} for call in calls
        ]
        history += [
            {
                "kind": "text",
                "id": message.id,
                "date": fields.Datetime.to_string(message.date),
                "direction": "inbound" if message.voiceml_sms_inbound else "outbound",
                "text": html2plaintext(message.body or "")[:120],
            }
            for message in self._voiceml_sms_messages(number, limit=CARD_HISTORY)
        ]
        history.sort(key=lambda line: line["date"], reverse=True)
        return {
            "number": number,
            "partner_id": partner.id,
            "name": partner.display_name or "",
            "email": partner.email or "",
            "shared": len(partners) > 1,
            "history": history[:CARD_HISTORY],
            "related": self._voiceml_card_related(partner, number),
        }

    @api.model
    def voiceml_phone_log_call(self, number, direction, result, minutes=0, note=""):
        """Log a call made elsewhere, by hand, on the contact with the number."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            raise UserError(self.env._("Only VoiceML users can log calls."))
        number = self.env["voiceml.call"]._voiceml_destination(number)
        if direction not in ("inbound", "outbound") or result not in LOGGED_RESULTS:
            raise UserError(self.env._("Choose the direction and the result."))
        if not (
            isinstance(minutes, int)
            and not isinstance(minutes, bool)
            and 0 <= minutes <= MAX_LOGGED_MINUTES
        ):
            raise UserError(
                self.env._("A call lasts 0 to %s minutes.", MAX_LOGGED_MINUTES)
            )
        note = note.strip()[:MAX_NOTE] if isinstance(note, str) else ""
        partners = self.env["res.partner"].search(
            [
                ("phone_sanitized", "=", number),
                ("company_id", "in", [False, self.env.company.id]),
            ],
            limit=2,
        )
        if len(partners) > 1:
            raise UserError(
                self.env._(
                    "Several contacts have this number: log the call on the contact."
                )
            )
        partner = partners or self.env["res.partner"].create(
            {"name": number, "phone": number}
        )
        labels = {
            "inbound": self.env._("Incoming"),
            "outbound": self.env._("Outgoing"),
            "answered": self.env._("answered"),
            "no_answer": self.env._("no answer"),
            "busy": self.env._("busy"),
            "voicemail": self.env._("voicemail"),
        }
        body = Markup("<p>%s</p>") % self.env._(
            "%(direction)s call with %(number)s logged by %(user)s: "
            "%(result)s, %(minutes)s min.",
            direction=labels[direction],
            number=number,
            user=user.name,
            result=labels[result],
            minutes=minutes,
        )
        if note:
            body += Markup("<p>%s</p>") % note
        partner.message_post(body=body, subtype_xmlid="mail.mt_note")
        return partner.id

    # call activities: the user's own

    @api.model
    def _voiceml_call_activity(self, activity_id):
        if not self.env.user.has_group("voiceml_connector.group_voiceml_user"):
            raise AccessError(self.env._("Only VoiceML users have call activities."))
        activity = (
            self.env["mail.activity"]
            .browse(activity_id if isinstance(activity_id, int) else 0)
            .exists()
        )
        if (
            not activity
            or activity.user_id != self.env.user
            or activity.activity_type_id.category != "phonecall"
        ):
            raise AccessError(self.env._("This is not one of your call activities."))
        return activity

    @api.model
    def _voiceml_activity_number(self, record):
        """The number to call for an activity's record: its own, or its contact's."""
        for name in ("phone_sanitized", "mobile", "phone"):
            value = name in record._fields and record[name]
            if isinstance(value, str) and value:
                formatted = (
                    record._phone_format(number=value)
                    if hasattr(record, "_phone_format")
                    else value
                )
                if formatted and E164.fullmatch(formatted):
                    return formatted
        partner = "partner_id" in record._fields and record.partner_id
        return (partner and partner.phone_sanitized) or ""

    @api.model
    def voiceml_phone_activities(self):
        """The user's call activities, the most urgent first."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        activities = self.env["mail.activity"].search(
            [
                ("user_id", "=", user.id),
                ("activity_type_id.category", "=", "phonecall"),
            ],
            order="date_deadline, id",
            limit=MAX_ACTIVITIES,
        )
        lines = []
        for activity in activities:
            record = self.env[activity.res_model].browse(activity.res_id)
            try:
                number = (
                    self._voiceml_activity_number(record) if record.exists() else ""
                )
            except AccessError:
                number = ""
            lines.append(
                {
                    "id": activity.id,
                    "summary": activity.summary or activity.activity_type_id.name,
                    "note": html2plaintext(activity.note or "")[:200],
                    "date": fields.Date.to_string(activity.date_deadline),
                    "state": activity.state,
                    "res_model": activity.res_model,
                    "res_id": activity.res_id,
                    "res_name": activity.res_name or "",
                    "number": number,
                }
            )
        return lines

    @api.model
    def voiceml_phone_activity_reschedule(self, activity_id, date):
        activity = self._voiceml_call_activity(activity_id)
        try:
            deadline = fields.Date.to_date(date)
        except (TypeError, ValueError):
            deadline = None
        if not deadline:
            raise UserError(self.env._("Choose the new date."))
        activity.date_deadline = deadline
        return True

    @api.model
    def voiceml_phone_activity_done(
        self, activity_id, result="", add_summary=False, follow_up=False
    ):
        """Mark a call activity done with what came of it.

        ``add_summary`` adds the summary of the latest call with the number,
        when it has one; ``follow_up`` plans a to-do for the next day.
        """
        activity = self._voiceml_call_activity(activity_id)
        feedback = result.strip()[:MAX_NOTE] if isinstance(result, str) else ""
        record = self.env[activity.res_model].browse(activity.res_id)
        if add_summary:
            try:
                number = self._voiceml_activity_number(record)
            except AccessError:
                number = ""
            call = number and self.env["voiceml.call"].search(
                [
                    ("company_id", "=", self.env.company.id),
                    ("summary", "!=", False),
                    "|",
                    ("from_number", "=", number),
                    ("to_number", "=", number),
                ],
                order="create_date desc, id desc",
                limit=1,
            )
            if call:
                feedback = "\n\n".join(
                    part for part in (feedback, call.summary) if part
                )
        if follow_up:
            record.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=fields.Date.context_today(self) + timedelta(days=1),
                summary=self.env._("Follow up on the call"),
                user_id=self.env.user.id,
            )
        activity.action_feedback(feedback=feedback or False)
        return True

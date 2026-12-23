"""Fill a throwaway database with fictional data for the screenshots.

Run by ``run.sh`` in ``odoo shell``, which provides ``env``. Every name is made up,
every number is in the 555-0100 to 555-0199 range kept for fiction, and every
address is under example.com. Nothing is sent to a provider: records it owns are
written with ``voiceml_sync``, as a load from the provider writes them.
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from markupsafe import Markup

from odoo import Command

env = env(  # noqa: F821
    context={
        "lang": "en_US",
        "tz": "America/New_York",
        "voiceml_sync": True,
        "no_reset_password": True,
        "mail_create_nosubscribe": True,
        "mail_auto_subscribe_no_notify": True,
        "tracking_disable": True,
    }
)
TZ = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
counter = iter(range(0x5C1E9A7B30D2, 0x7FFFFFFFFFFF, 0x1D3F5B79))


def sid(prefix):
    return f"{prefix}{next(counter) * 0x9E3779B97F4A7C15F39CC0605CEDC835 % 16**32:032x}"


# The last working day at 14:40: office hours, whenever the script runs
now = datetime.now(TZ)
anchor = datetime.combine(now.date(), time(14, 40), TZ)
while anchor > now or anchor.weekday() > 4:
    anchor -= timedelta(days=1)


def ago(days=0, hours=0, minutes=0):
    moment = anchor - timedelta(days=days, hours=hours, minutes=minutes)
    return moment.astimezone(UTC).replace(tzinfo=None)


def set_date(record, date):
    env.flush_all()
    env.cr.execute(
        f'UPDATE "{record._table}" SET create_date = %s WHERE id = %s',  # pylint: disable=sql-injection
        [date, record.id],
    )
    record.invalidate_recordset()


# Company

params = env["ir.config_parameter"].sudo()
params.set_str("web.base.url", "https://odoo.example.com")
params.set_bool("web.base.url.freeze", True)
usa = env.ref("base.us")
company = env.company
company.write(
    {
        "name": "Harborline Supply",
        "country_id": usa.id,
        "phone": "+12125550100",
        "email": "hello@harborline.example.com",
        "voiceml_provider": "voiceml",
        "voiceml_account_sid": sid("AC"),
        "voiceml_api_key": "not-a-real-key",
        "voiceml_fetch_prices": True,
        "voiceml_balance": "184.20 USD",
        "voiceml_phone_enabled": True,
        "voiceml_signing_key_sid": sid("SK"),
        "voiceml_signing_key_secret": "not-a-real-secret-not-a-real-secret",
        "voiceml_phone_app_sid": sid("AP"),
        "voiceml_park_slots": 3,
        "voiceml_browser_recording": "choice",
        "voiceml_transcribe_voicemail": True,
        "voiceml_analyze_calls": True,
        "voiceml_speech_model": "speech-model",
        "voiceml_sms": True,
        "voiceml_relay_url": "wss://relay.example.com",
        "voiceml_llm_url": "https://llm.example.com/v1",
        "voiceml_llm_model": "chat-model",
        "voiceml_llm_key": "not-a-real-key",
    }
)

# Users

phone_user = env.ref("voiceml_connector.group_voiceml_user")
phone_admin = env.ref("voiceml_connector.group_voiceml_admin")
internal = env.ref("base.group_user")


def user(name, login, *groups, **values):
    return env["res.users"].create(
        {
            "name": name,
            "login": login,
            "password": login,
            "email": f"{login}@harborline.example.com",
            "tz": "America/New_York",
            "voiceml_ring_browser": True,
            "group_ids": [Command.set([g.id for g in (internal, phone_user, *groups)])],
            **values,
        }
    )


dana = user(
    "Dana Reyes",
    "dana",
    phone_admin,
    env.ref("base.group_system"),
    env.ref("base.group_partner_manager"),
    env.ref("sales_team.group_sale_manager"),
)
sales = env.ref("sales_team.group_sale_salesman")
dana.tour_enabled = False  # no onboarding pointer over the pages
marcus = user("Marcus Webb", "marcus", sales)
priya = user("Priya Nair", "priya", sales)
tom = user("Tom Okafor", "tom")
elena = user("Elena Fischer", "elena")
elena.voiceml_dnd_until = datetime.now() + timedelta(hours=6)
team = dana | marcus | priya
env["crm.team"].search([], limit=1).write(
    {"name": "Sales", "member_ids": [Command.set(team.ids)]}
)

# Contacts


def contact(name, phone, parent=None, **values):
    return env["res.partner"].create(
        {
            "name": name,
            "phone": phone,
            "country_id": usa.id,
            "parent_id": parent.id if parent else False,
            **values,
        }
    )


bluefin = contact(
    "Bluefin Kitchens",
    "+12125550110",
    is_company=True,
    street="48 Wharf Street",
    city="New York",
    zip="10004",
    email="office@bluefin.example.com",
)
maple = contact("Maple & Rye Bakery", "+16175550120", is_company=True, city="Boston")
northgate = contact("Northgate Hotels", "+13125550130", is_company=True, city="Chicago")
sofia = contact(
    "Sofia Lindqvist",
    "+12125550111",
    bluefin,
    function="Purchasing Manager",
    email="sofia@bluefin.example.com",
)
owen = contact("Owen Hartley", "+16175550121", maple, email="owen@maple.example.com")
grace = contact(
    "Grace Adeyemi", "+13125550131", northgate, email="grace@northgate.example.com"
)
noah = contact("Noah Castellano", "+14155550140", email="noah@example.com")
irene = contact("Irene Kowalski", "+15035550150", email="irene@example.com")

# Routing: agent, queue, menu, numbers

tools = env["voiceml.agent.tool"].search(
    [
        (
            "key",
            "in",
            (
                "find_contact",
                "create_record",
                "schedule_callback",
                "log_note",
                "transfer",
                "end_call",
            ),
        )
    ]
)
agent = env["voiceml.agent"].create(
    {
        "name": "After-Hours Reception",
        "language": "en-US",
        "welcome_greeting": "Hello, you have reached Harborline Supply. "
        "I am an AI assistant. How can I help you today?",
        "system_prompt": "You answer calls for Harborline Supply, a wholesaler of "
        "kitchen equipment.\nFind the caller's contact first. Take orders and "
        "questions as a note, offer a callback on the next working day, and "
        "transfer urgent delivery problems to a person.\nNever quote prices.",
        "tool_ids": [Command.set(tools.ids)],
        "handoff_user_ids": [Command.set((marcus | priya).ids)],
        "max_duration": 600,
        "call_timezone": "America/New_York",
    }
)
queue = env["voiceml.queue"].create(
    {
        "name": "Customer Support",
        "company_id": company.id,
        "sid": sid("QU"),
        "agent_ids": [Command.set((dana | tom | priya).ids)],
        "max_size": 20,
        "wait_timeout": 600,
        "fallback_user_id": marcus.id,
    }
)
hours_menu = env["voiceml.menu"].create(
    {
        "name": "Hours and Directions",
        "welcome": "We are open Monday to Friday, from 9 to 5, at 12 Pier Road.",
        "option_ids": [
            Command.create({"digit": "9", "label": "goodbye", "action": "hangup"})
        ],
    }
)
menu = env["voiceml.menu"].create(
    {
        "name": "Main Menu",
        "welcome": "Thank you for calling Harborline Supply.",
        "invalid": "Sorry, that is not one of the choices.",
        "timeout": 6,
        "option_ids": [
            Command.create({"digit": "1", "label": "sales", "user_id": marcus.id}),
            Command.create({"digit": "2", "label": "orders", "user_id": priya.id}),
            Command.create(
                {"digit": "3", "label": "the warehouse", "phone": "+12125550160"}
            ),
            Command.create(
                {
                    "digit": "4",
                    "label": "hours and directions",
                    "submenu_id": hours_menu.id,
                }
            ),
        ],
    }
)


def number(phone, name, **values):
    return env["voiceml.number"].create(
        {
            "phone": phone,
            "sid": sid("PN"),
            "friendly_name": name,
            "company_id": company.id,
            "voiceml_sms_capable": True,
            "voiceml_mms_capable": True,
            "voiceml_capabilities_synced": True,
            **values,
        }
    )


year = anchor.year + 1
main_line = number(
    "+12125550100",
    "Main Line",
    ring_user_ids=[Command.set(team.ids)],
    ring_timeout=25,
    ring_greeting="All our colleagues are on a call. Please leave a message.",
    call_record=True,
    target_model_id=env["ir.model"]._get_id("crm.lead"),
    business_hours=True,
    business_hours_tz="America/New_York",
    closed_action="message",
    closed_message="We are closed. Our hours are Monday to Friday, 9 to 5.",
    holiday_ids=[
        Command.create({"date": f"{year}-01-01", "name": "New Year's Day"}),
        Command.create(
            {
                "date": f"{year}-07-03",
                "name": "Early close",
                "open": 9.0,
                "close": 13.0,
            }
        ),
    ],
)
number("+12125550101", "Support", queue_id=queue.id)
number("+12125550102", "Switchboard", menu_id=menu.id)
number("+12125550103", "After Hours", agent_id=agent.id)
number("+12125550104", "Dana, Direct", user_id=dana.id)
company.voiceml_sms_number_id = main_line
for record in env["voiceml.number"].search([]):
    env["voiceml.caller.id"].create(
        {
            "phone": record.phone,
            "name": record.friendly_name,
            "kind": "did",
            "sid": record.sid,
            "state": "validated",
            "is_default": record == main_line,
        }
    )

# SIP

desk_list = env["voiceml.sip.credential.list"].create(
    {"friendly_name": "Desk Phones", "sid": sid("CL")}
)
domain = env["voiceml.sip.domain"].create(
    {
        "domain_name": "harborline.sip.example.com",
        "friendly_name": "Office desk phones",
        "sid": sid("SD"),
        "sip_registration": True,
        "secure": True,
        "call_credential_list_ids": [Command.set(desk_list.ids)],
        "register_credential_list_ids": [Command.set(desk_list.ids)],
        "voice_url": "https://odoo.example.com/voiceml/webhook/sip",
        "status_callback_url": "https://odoo.example.com/voiceml/webhook/call-status",
    }
)
for name, owner, device in (
    ("101", dana, "Desk phone, front office"),
    ("102", marcus, "Desk phone, sales"),
    ("103", priya, "Softphone"),
    ("104", tom, "Desk phone, support"),
    ("110", False, "Warehouse door phone"),
    ("111", False, False),
):
    env["voiceml.sip.credential"].create(
        {
            "username": name,
            "credential_list_id": desk_list.id,
            "sid": sid("CR"),
            "user_id": owner.id if owner else False,
            "registered": bool(device),
            "device": device,
            "last_registered": ago(minutes=len(name) * 7) if device else False,
        }
    )

# Calls


def call(direction, other, date, status="completed", duration=0, **values):
    ours = "+12125550100"
    phone = other.phone if other and hasattr(other, "phone") else other
    record = env["voiceml.call"].create(
        {
            "sid": sid("CA"),
            "company_id": company.id,
            "direction": direction,
            "from_number": phone if direction == "inbound" else ours,
            "to_number": ours if direction == "inbound" else phone,
            "partner_id": other.id if hasattr(other, "id") else False,
            "status": status,
            "duration": duration,
            "date_end": date + timedelta(seconds=duration + 9),
            "price": round(-0.0085 * (duration // 60 + 1), 4) if duration else 0,
            "price_unit": "USD",
            "price_done": True,
            **values,
        }
    )
    set_date(record, date)
    return record


def audio(name):
    return env["ir.attachment"].create(
        {"name": name, "raw": b"RIFF", "mimetype": "audio/wav"}
    )


lead = env["crm.lead"].create(
    {
        "name": "Kitchen refit, second restaurant",
        "type": "opportunity",
        "partner_id": sofia.id,
        "phone": sofia.phone,
        "email_from": sofia.email,
        "expected_revenue": 28500,
        "probability": 60,
        "user_id": dana.id,
        "company_id": company.id,
        "date_deadline": (anchor + timedelta(days=21)).date(),
    }
)
for name, partner, revenue, owner in (
    ("Bakery ovens, spring order", owen, 12400, marcus),
    ("Room-service trolleys", grace, 39900, priya),
):
    env["crm.lead"].create(
        {
            "name": name,
            "type": "opportunity",
            "partner_id": partner.id,
            "phone": partner.phone,
            "expected_revenue": revenue,
            "user_id": owner.id,
            "company_id": company.id,
        }
    )

call("inbound", grace, ago(days=2, hours=4), duration=312, user_id=priya.id)
call("outbound", noah, ago(days=2, hours=1), status="no-answer", user_id=dana.id)
call("outbound", sofia, ago(days=1, hours=5), duration=188, user_id=dana.id)
call(
    "internal",
    False,
    ago(days=1, hours=3),
    duration=74,
    from_number="101",
    to_number="102",
    user_id=dana.id,
    peer_user_id=marcus.id,
)
voicemail = call(
    "inbound",
    irene,
    ago(days=1, hours=1),
    status="completed",
    duration=41,
    missed=True,
    user_id=dana.id,
    voicemail_sid=sid("RE"),
    voicemail_transcript="Hello, this is Irene Kowalski. The mixer arrived today and "
    "it works, but the whisk is missing from the box. Could you call me back?",
)
voicemail.voicemail_id = audio("voicemail-irene-kowalski.wav")
agent_call = call(
    "inbound",
    owen,
    ago(days=0, hours=6, minutes=52),
    duration=146,
    agent_id=agent.id,
    agent_outcome="completed",
    to_number="+12125550103",
    transcript="Agent: Hello, you have reached Harborline Supply. I am an AI "
    "assistant. How can I help you today?\n"
    "Caller: Hi, this is Owen from Maple and Rye. One of the two ovens we ordered "
    "came with a cracked door.\n"
    "Agent: I am sorry to hear that, Owen. I found your contact. Is the oven usable "
    "right now?\n"
    "Caller: No, and we bake on Friday, so we need a new door before then.\n"
    "Agent: I noted a cracked door on one oven, needed before Friday. May a "
    "colleague call you this morning on this number?\n"
    "Caller: Yes, any time after nine.\n"
    "Agent: Done. A colleague will call you after nine. Thank you for calling.",
    summary="One of two ovens arrived with a cracked door and cannot be used. The "
    "customer bakes on Friday and needs a replacement door before then. A callback "
    "after 9:00 was scheduled.",
)
call("outbound", owen, ago(hours=5, minutes=20), duration=257, user_id=marcus.id)
call(
    "inbound",
    "+17185550170",
    ago(hours=4, minutes=8),
    status="no-answer",
    missed=True,
    user_id=dana.id,
)
call(
    "inbound",
    grace,
    ago(hours=2, minutes=35),
    duration=96,
    ring_user_ids=[Command.set(team.ids)],
    user_id=priya.id,
)
call("outbound", irene, ago(hours=1, minutes=50), duration=133, user_id=dana.id)
recorded = call(
    "inbound",
    sofia,
    ago(minutes=42),
    duration=421,
    user_id=dana.id,
    ring_user_ids=[Command.set(team.ids)],
    recording_sid=sid("RE"),
    analysis_state="completed",
    transcript="Sofia asks whether the refit quote can include the second "
    "restaurant. Dana confirms and proposes a visit on Tuesday at ten.",
    summary="Sofia wants the quote extended to the second restaurant, with the same "
    "ventilation hoods. Site visit agreed for Tuesday at 10:00; the updated quote is "
    "due by the end of that week.",
)
recorded.recording_id = audio("recording-sofia-lindqvist.wav")
env.flush_all()
for record in env["voiceml.call"].search([("direction", "!=", "internal")]):
    if record.partner_id:
        record._voiceml_post_summary()

# Someone is on the phone now: a colleague shows as busy
live = call("outbound", noah, datetime.now(), status="in-progress", user_id=marcus.id)
live.date_end = False
set_date(live, datetime.now() - timedelta(minutes=2))

# Waiting callers and a parked call

for caller, seconds in ((grace, 95), ("+17185550171", 40)):
    waiting = call(
        "inbound",
        caller,
        datetime.now(),
        status="in-progress",
        to_number="+12125550101",
    )
    waiting.date_end = False
    set_date(waiting, datetime.now() - timedelta(seconds=seconds))
    env["voiceml.queue.call"].create(
        {
            "queue_id": queue.id,
            "company_id": company.id,
            "call_id": waiting.id,
            "call_sid": waiting.sid,
            "remote": waiting.from_number,
            "enqueued_at": datetime.now() - timedelta(seconds=seconds),
        }
    )

# Texts


def text(partner, body, date, inbound):
    message = partner.message_post(
        body=Markup("<p>%s</p>") % body,
        message_type="comment",
        subtype_xmlid="mail.mt_comment",
        author_id=partner.id if inbound else dana.partner_id.id,
        date=date,
    )
    message.sudo().write(
        {
            "message_type": "sms",
            "voiceml_sms_number": partner.phone_sanitized,
            "voiceml_sms_inbound": inbound,
        }
    )
    return message


for partner, texts in (
    (
        noah,
        (("Is the stand mixer back in stock?", ago(days=1, hours=2), True),),
    ),
    (
        irene,
        (
            (
                "The whisk is on its way. It should reach you on Thursday.",
                ago(hours=1, minutes=44),
                False,
            ),
            ("Wonderful, thank you!", ago(hours=1, minutes=40), True),
        ),
    ),
    (
        sofia,
        (
            (
                "Hi Sofia, does Tuesday at 10 suit you for the site visit?",
                ago(minutes=31),
                False,
            ),
            (
                "Yes, perfect. Please use the side entrance on Wharf Street.",
                ago(minutes=27),
                True,
            ),
            ("Will do. I will bring the hood samples.", ago(minutes=25), False),
            (
                "Great. Can you also bring the updated floor plan?",
                ago(minutes=12),
                True,
            ),
        ),
    ),
):
    for body, date, inbound in texts:
        text(partner, body, date, inbound)
messages = env["mail.message"].search([("voiceml_sms_number", "!=", False)])
for partner in (noah, irene):
    env["voiceml.sms.read"]._mark(
        dana, company, partner.phone_sanitized, max(messages.ids)
    )

# Planned calls

call_type = env.ref("mail.mail_activity_data_call")
for record, summary, days in (
    (sofia, "Confirm Tuesday's visit", 0),
    (noah, "Mixer is back in stock", 1),
    (grace, "Trolley samples", 3),
):
    record.activity_schedule(
        activity_type_id=call_type.id,
        summary=summary,
        user_id=dana.id,
        date_deadline=datetime.now(TZ).date() + timedelta(days=days),
    )

env.cr.commit()

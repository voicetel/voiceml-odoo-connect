# Configuration

Everything is configured per company. The order below is the order that works on a new
installation.

1. [Account](#1-account)
2. [Sync](#2-sync-the-account)
3. [Users](#3-users)
4. [Numbers](#4-numbers)
5. [Caller IDs](#5-caller-ids)
6. [Apps](#6-apps)
7. [SIP and the browser phone](#7-sip-and-the-browser-phone)
8. [SMS](#8-sms)
9. [AI voice agents](#9-ai-voice-agents)
10. [Recorded-call analysis](#10-recorded-call-analysis)
11. [CRM](#11-crm)
12. [System parameters](#12-system-parameters)

## Who can configure what

| Group                   | Can                                                                                                                                               |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML / User          | Use click-to-call and their browser phone, see their own calls, set their own phone and greeting, place AI calls                                  |
| VoiceML / Administrator | Everything above for all users, plus numbers, apps, caller IDs, menus, agents, SIP domains and extensions, and the settings                       |
| Settings (system admin) | Everything, plus read and write the API key and the language model key, and change the provider, the API host, the LLM base URL and the relay URL |

Odoo's system administrators are VoiceML administrators automatically.

The provider, the API host, the LLM base URL and the relay URL decide where the API key
and the language model key are sent, so they are protected like the keys. A VoiceML
administrator who is not a system administrator can open the settings and change
everything else, but changing one of these four is refused with "Only system
administrators can change the provider, the API host, the LLM base URL and the relay
URL."

## 1. Account

**Settings › VoiceML › Account**

| Field                | Meaning                                                                                                                                                                               |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Voice Provider       | `VoiceML` or `Twilio`. Selects the [provider profile](provider-profiles.md). System administrators only.                                                                              |
| API Host             | Filled from the profile when the provider changes; editable. A bare hostname such as `voiceml.voicetel.com`. Requests always use `https`. System administrators only.                 |
| VoiceML Account SID  | `AC` followed by 32 letters or digits. One account can be linked to one company only.                                                                                                 |
| API Key              | The account's API key. It authenticates REST requests and is the key webhooks are signed with. On Twilio this is the Auth Token. Readable and writable by system administrators only. |
| Fetch Call Prices    | Read the price of finished calls every five minutes.                                                                                                                                  |
| Transcribe Voicemail | Ask the provider to transcribe voicemail recordings. US English only.                                                                                                                 |
| Balance              | The last balance read with **Get Balance**.                                                                                                                                           |

Buttons:

- **Sync Account**: see the next section.
- **Get Balance**: reads the account balance and stores it as "amount currency".

Before anything else works, Odoo's base URL must be public `https://`; see
[Make Odoo reachable](installation.md#make-odoo-reachable).

## 2. Sync the account

**Sync Account** does four things, in this order:

1. **Apps.** Each app defined in Odoo is created or updated as an Application on the
   account, with its voice URL pointing at Odoo. An Application that was deleted on the
   account is created again.
2. **Numbers.** Every phone number on the account becomes a `voiceml.number` record. A
   number that has left the account is deleted in Odoo and named in the result message.
   A number marked **Ignored** is never touched.
3. **Caller IDs.** One caller ID per account number, plus the account's verified
   outgoing caller IDs. Validated entries that are no longer on the account are removed.
4. **SIP.** The account's SIP domains, credential lists and credentials are mirrored;
   records that have left the account are deleted. See
   [SIP and the browser phone](#7-sip-and-the-browser-phone).

Sync is idempotent: running it twice changes nothing the second time. Apart from
registering apps, it never pushes anything to the provider; routing is pushed when you
save a number. It reports one summary notification, which stays on screen if numbers
were removed or if something went wrong with SIP.

The SIP step stands apart from the first three:

- One SIP record with an invalid domain name or username is skipped, and the rest are
  synced. The notification then ends with "Skipped _n_ SIP records with an invalid
  domain or username; see the server log."
- If the SIP step fails as a whole (for example on an account without SIP), apps,
  numbers and caller IDs are still synced, the SIP records stay exactly as they were,
  and the notification says "SIP domains and extensions were not synced: _reason_".

Run Sync again after buying or releasing a number, after adding an app, after verifying
a caller ID outside Odoo, and after adding a SIP domain or credential on the provider.

## 3. Users

Each user sets these under **My Preferences › VoiceML**; administrators can set them on
the user form.

| Field              | Default | Meaning                                                                                                                                                       |
| ------------------ | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML Phone      | empty   | The user's own phone in E.164 form (`+15551234567`). Calls to a number routed to the user ring this phone. The callback form of click-to-call rings it first. |
| Ring Timeout       | 20      | Seconds to ring before voicemail. 5 to 600.                                                                                                                   |
| Screen Calls       | on      | The user hears who is calling and presses 1 to accept. Stops a mobile's own voicemail from taking the call.                                                   |
| Outgoing Caller ID | empty   | The validated caller ID shown to people the user calls. Empty uses the company default.                                                                       |
| Voicemail Greeting | empty   | Text spoken to a caller who reaches the user's voicemail (the first 500 characters). Empty uses "Please leave a message after the tone."                      |

A user can choose only a validated caller ID of one of their own companies; anything
else is refused with "Choose a validated caller ID of one of your companies."

To ring the browser on VoiceML, select the receiving company and open **Settings › Users
› VoiceML**. Enable **Ring VoiceML Browser** for a VoiceML user with a mapped SIP
extension, domain and stored password. Assign the number to that **Ring User**. Keep
**VoiceML Phone** set to ring both destinations, or clear it for browser-only calls.
Without either destination, calls go to voicemail.

## 4. Numbers

**VoiceML › Configuration › Numbers**

Numbers are created by Sync, never by hand. On each number choose at most one
destination; a second one is refused with "Route a number to one destination only."

| Field      | Effect                                                              |
| ---------- | ------------------------------------------------------------------- |
| Ring User  | Ring that user's phone, with their screening, timeout and voicemail |
| App        | Run a call-flow app                                                 |
| Agent      | Connect the caller to an AI voice agent                             |
| Ring Group | Ring several users at once; the first to answer takes the call      |
| Menu       | Play a spoken menu of digit choices                                 |

**Record User Calls** records calls routed to a user from the moment the user answers;
the recording is stored on the call like voicemail.

### Business hours

**Answer Within Hours** routes calls to the number's **Ring User** only inside a weekly
schedule: an opening and a closing hour per weekday (0 to 24) and a timezone. The
default is 9 to 17 from Monday to Friday and closed at the weekend. It has no effect on
a number routed to an app, an agent, a ring group or a menu.

- Equal opening and closing hours mean closed all day.
- A closing hour earlier than the opening hour means the day closes after midnight: the
  schedule then covers the next morning up to the closing hour.
- **Holidays** replace the weekday's hours for one date, in the number's timezone. Leave
  the hours equal to close the whole day, or give the date its own hours; a closing hour
  earlier than the opening closes after midnight, as on a weekday. A date has one
  holiday, and holidays apply only while **Answer Within Hours** is on.
- When closed, the caller hears the **Message When Closed** (the first 500 characters)
  and the call ends, or goes to the user's voicemail when **When Closed** is set to
  that.
- The schedule is checked first. A closed number plays its message even when its user
  has no VoiceML Phone.

### Ring groups

A **Ring Group** rings every listed user who has a VoiceML Phone at once (each with
their own screening) for **Rings For** seconds (5 to 600, default 20). If nobody
answers, or no member has a phone, the caller hears the group's **Voicemail Greeting**
and can leave one message, which notifies every member.

- A group has at most ten members ("A ring group has at most 10 members."), and every
  member must belong to the number's company.
- The members are recorded on the call. Each of them sees the call in **VoiceML ›
  Calls** and can play its voicemail.

### Menus

A **Menu** is a spoken call flow: a welcome message, then one option per key. An option
dials a user, dials a number, opens another menu or hangs up. Build menus under
**VoiceML › Configuration › Menus**.

- Each key (`0`-`9`, `*`, `#`) can be used once in a menu ("Each key can be used only
  once in a menu.").
- A user and a submenu chosen in an option must belong to the menu's company.
- **Gather Timeout** is how many seconds the menu waits for a key: 1 to 30, default 5.
- A caller who presses an unknown key hears the **Invalid Message**, then the menu
  again.
- A user reached through a menu becomes the call's user: the call appears in their call
  list and they get its voicemail notice. Such a call rings with the user's screening
  and voicemail, but without the number's recording or business hours.
- An option whose submenu can no longer be used (it belongs to another company) answers
  "Sorry, this option is not available."

### Records from calls

**Create a Record From Calls** creates a record of the number's Target Model for each
call to it, whatever the destination (user, app, agent, ring group or menu): an unknown
caller becomes a contact, and the record is linked to both the contact and the call. The
**Create Record** button on a call does the same on demand.

A number with no destination answers "Sorry, this number cannot take calls right now."
and hangs up.

### What is pushed to the provider

Saving a destination, or clearing **Ignored**, pushes three URLs to the provider for
that number, all `POST`:

| Provider setting | URL                                      |
| ---------------- | ---------------------------------------- |
| Voice URL        | `<base URL>/voiceml/webhook/number`      |
| Status callback  | `<base URL>/voiceml/webhook/call-status` |
| SMS URL          | `<base URL>/voiceml/webhook/sms`         |

If the push fails, the save is rolled back and the error is shown.

**Ignored** tells the module to leave a number alone: Sync does not update or delete it,
and saving it pushes nothing.

**Inbound SMS** (Target Model, Default Values) decides what happens to a text message
from an unknown conversation; see [SMS](sms.md#inbound-routing).

## 5. Caller IDs

**VoiceML › Configuration › Caller IDs**

A caller ID is a number you may present on outgoing calls.

- **Account Number**: created by Sync for each number on the account; always validated.
- **External Number**: a number you own elsewhere. Create it, press **Verify by Call**,
  answer the call on that number and enter the code shown on the form. The provider's
  callback then marks it **Validated**, or **Failed**.

**Make Default** sets the company's default caller ID. Only a validated entry can be the
default, and each company has one.

Which caller ID a call uses:

| Call                             | Caller ID                                                                                                                   |
| -------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| Click-to-call by callback        | The user's Outgoing Caller ID when it is validated and belongs to the current company, else the company's validated default |
| Call from the browser phone      | Decided by the provider for the extension, not by Odoo                                                                      |
| Outbound agent call              | The company default, else the first account number that is not ignored                                                      |
| Inbound call forwarded to a user | The original caller's number is passed through                                                                              |

## 6. Apps

**VoiceML › Configuration › Apps**

An app is a call flow you write. Route a number to it, or let the provider call it
directly at `/voiceml/webhook/app/<id>` (Sync registers that URL as an Application).
There are three types.

### Markup

A TwiML document as a Jinja2 template. The request's parameters are in `params`. Values
are escaped, so a caller cannot inject verbs through a parameter.

```xml
<Response>
  <Say>Hello, you are calling from {{ params.From }}.</Say>
  <Dial>+15551234567</Dial>
</Response>
```

The template renders in a sandbox. The result must be a well-formed document whose root
is `<Response>`; otherwise the call is hung up and a warning is logged.

### Python

A snippet that sets `response` to one element or a list of elements. Only two names are
available: `E`, the element builder, and `params`, a copy of the request parameters.

```python
if params.get("From", "").startswith("+1"):
    response = [E("Say", "Welcome."), E("Dial", E("Number", "+15551234567"))]
else:
    response = [E("Say", "Sorry, we cannot take this call."), E("Hangup")]
```

`E(tag, *children, **attributes)`: a string child becomes text, an element child is
nested, an attribute set to `None` is dropped, and `True`/`False` become `true`/`false`.
The snippet runs through Odoo's `safe_eval`: no imports, no attribute access to
internals.

### Method

Calls a method on an Odoo model. The method's name must start with `voiceml_route_`; it
receives the parameter dictionary and returns one element or a list.

```python
from odoo import models
from odoo.addons.voiceml_connector.tools.markup import E


class ResPartner(models.Model):
    _inherit = "res.partner"

    def voiceml_route_support(self, params):
        partner = self.search([("phone_sanitized", "=", params.get("From"))], limit=1)
        name = partner.name or "there"
        return [E("Say", f"Hello {name}."), E("Dial", E("Number", "+15551234567"))]
```

The method runs as the webhook technical user, which can read only VoiceML records and
contacts. A method that needs more must use `sudo()` itself.

### When an app fails

A template or snippet is checked when you save it: a template that does not parse, or a
snippet that does not compile or uses a forbidden construct, is refused. An app that
still fails during a call is logged with its error, and the caller is hung up on
politely instead of hearing a provider error. Test an app with a real call before you
route a public number to it.

## 7. SIP and the browser phone

**Sync Account** pulls the account's SIP domains, credential lists and credentials. They
come from Sync only: the lists and forms under **VoiceML › Configuration** have no
**New** button, and only VoiceML administrators can open them.

- **SIP Domains**: each `sip.example.com` the account owns. The browser phone registers
  on a domain. The domain name is read-only. Changing the **Friendly Name** renames the
  domain at the provider and changes nothing else.
- **Credential Lists**: the named groups of credentials.
- **Extensions**: each credential (username + password) is one extension.

To give a user a browser phone:

1. Open the extension and set its **Extension User** and its **Domain**. A user can have
   one extension per company.
2. Press **Rotate Password**. Odoo generates a new password, pushes it to the provider
   and keeps it so the user's browser phone can register. Until this is done Odoo does
   not know the password, and the user has no phone icon.
3. On the domain, press **Route Calls** once. It points the domain's voice URL at Odoo
   (`/voiceml/webhook/sip`), so that SIP calls to the domain's extensions ring their
   users. Only this button does that; renaming a domain never changes its routing.

**Rotate Password** and **Route Calls** need the VoiceML / Administrator group. The
stored password is readable only by system administrators, and it is sent to the browser
of the extension's own user. Assigning an extension to another user clears the stored
password, so the new user cannot register until **Rotate Password** is pressed again.

How the browser phone behaves:

- **The icon.** The phone icon appears in the top-right of the web client only for a
  user whose extension has a domain and a stored password.
- **Network.** The phone registers over secure WebSocket on the port named by the
  provider profile key `sip_wss_port`: 8443 for VoiceML, 443 for Twilio. Permit that
  outbound TCP port, and enable SIP registration on the provider's domain.
- **Reconnecting.** When the connection or the registration is lost, the phone tries
  again after 2 seconds and doubles the wait each time, up to 60 seconds.
- **A refused password.** When the provider refuses the password, the phone fetches the
  current one from Odoo once and tries again, because it may have been rotated since the
  page was loaded. If that is refused too, the phone stops and shows **Sign-in refused**
  with a **Retry** button.
- **Numbers.** Before it dials, the phone asks Odoo to put the number in E.164 form,
  using the company's country as the default region. An extension of up to six digits,
  and a keypad entry containing `*` or `#`, are dialled as typed.
- **The Call button.** With a registered phone, **Call** on a phone field dials from the
  browser. A field value the phone cannot dial falls back to the callback described in
  [Click-to-call](call-routing.md#click-to-call).
- **Inbound.** SIP calls to `sip:<extension>@<domain>` ring the browser. Enable **Ring
  VoiceML Browser** to also receive calls routed to the user.
- **Call log.** Calls from the browser phone are logged only on the VoiceML provider and
  only for `+`E.164 destinations, after the provider confirms the call. See
  [Calls from the browser phone](call-routing.md#calls-from-the-browser-phone).

#### On a Twilio company

The SIP browser phone cannot register on Twilio. Two optional add-ons put the same phone
panel on Twilio's Voice JavaScript SDK. A system administrator switches on **Settings ›
VoiceML › Account › Twilio Browser Transport**, enters a Twilio API key pair and a TwiML
App SID, and presses **Route Browser Calls to Odoo**. For incoming calls a VoiceML
administrator selects **Ring Twilio Browser** on the user's form. Setup, the call paths
and the limits are in [Twilio browser phone](twilio-browser-phone.md).

## 8. SMS

**Settings › VoiceML › SMS**

| Field                | Meaning                                                           |
| -------------------- | ----------------------------------------------------------------- |
| Send SMS via VoiceML | Route this company's outgoing SMS through the account             |
| Default SMS Number   | The number messages are sent from unless the sender picks another |

**Send From** in the SMS composer is shown only when the company sends through VoiceML,
and lists only the company's numbers that are not ignored.

Details are in [SMS](sms.md).

## 9. AI voice agents

### Relay and language model

**Settings › VoiceML › AI Voice Agent**

| Field        | Meaning                                                                                                           |
| ------------ | ----------------------------------------------------------------------------------------------------------------- |
| Relay URL    | Public `wss://` base URL of the relay, without query string or credentials, for example `wss://relay.example.com` |
| LLM Base URL | `https://` base URL of an OpenAI-compatible API, for example `https://api.openai.com/v1`                          |
| LLM Model    | The model name sent in each request                                                                               |
| LLM API Key  | Bearer key for that API. System administrators only.                                                              |

All four are needed before an agent can take a call. The Relay URL has no path: the
relay must be served at the root of its host. Only a system administrator can change the
Relay URL and the LLM Base URL.

### Agents

**VoiceML › Configuration › Agents**

| Field                        | Default                                                             | Rule                                                                                                                                                                             |
| ---------------------------- | ------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Name                         |                                                                     | Required                                                                                                                                                                         |
| Language                     | `en-US`                                                             | A BCP-47 tag                                                                                                                                                                     |
| Voice                        | empty                                                               | A voice ID of the text-to-speech provider; up to 100 characters. Empty uses the provider's default.                                                                              |
| Welcome Greeting             | "Hello, you are speaking with an AI assistant. How can I help you?" | Up to 500 characters. Must say the caller is speaking with an AI: it has to contain "AI", "A.I.", "IA", "KI", or a word starting with "artifici", "automat", "virtu" or "robot". |
| System Prompt                | "Help the caller concisely."                                        | Up to 20,000 characters                                                                                                                                                          |
| Enabled Tools                | none                                                                | Chosen from a fixed list; see [AI voice agents](ai-agents.md#tools)                                                                                                              |
| Handoff Targets              | none                                                                | Users the agent may transfer to or schedule callbacks for                                                                                                                        |
| Maximum Call Duration        | 600                                                                 | Seconds, 10 to 14,400                                                                                                                                                            |
| Max Turns                    | 30                                                                  | Caller turns, 1 to 100                                                                                                                                                           |
| Record Calls                 | off                                                                 | Start a recording when the session starts                                                                                                                                        |
| Target Model, Default Values | empty                                                               | Where the `create_record` tool creates records                                                                                                                                   |
| Calling Window Starts / Ends | 9.0 / 17.0                                                          | Hours, 0 to 24. Equal values mean always open. A start later than the end wraps past midnight.                                                                                   |
| Calling Timezone             | UTC                                                                 | The timezone the calling window is checked in                                                                                                                                    |
| Use the Contact's Timezone   | off                                                                 | Check the window in the contact's own timezone when it has one. Leave it off unless your contacts' timezones are maintained; see [Calling window](ai-agents.md#calling-window).  |

Shown only when the provider profile allows them:

| Field                  | Shown when                        | Rule                                 |
| ---------------------- | --------------------------------- | ------------------------------------ |
| Interruptible          | all relay attributes are honoured | Any input, Speech, DTMF or None      |
| Speech Timeout (ms)    | all relay attributes are honoured | 0 (provider default) or 600 to 5,000 |
| TTS Provider           | speech providers are set per call | Google, Amazon or ElevenLabs         |
| Transcription Provider | speech providers are set per call | Google or Deepgram                   |

### Consent for outbound agent calls

On a contact, the **AI Call Consent** tab holds:

| Field           | Meaning                                    |
| --------------- | ------------------------------------------ |
| AI Call Consent | Prior Express, or Prior Express Written    |
| Consent Source  | Where the consent came from                |
| Consent Date    | When it was given; cannot be in the future |
| Consent Scope   | What it covers                             |
| Consent Revoked | When it was withdrawn                      |

An outbound agent call is refused unless type, source, date and scope are all filled and
Consent Revoked is empty. Changes to these fields are logged in the contact's chatter.
These fields record what you were told; the module does not judge whether a consent is
sufficient for a given call.

## 10. Recorded-call analysis

**Settings › VoiceML › Recorded Calls**

Odoo can transcribe and summarise the stored recordings of ordinary calls, the ones
recorded with **Record User Calls**. It does this itself, with the company's model API;
the relay is not involved.

| Field                                   | Meaning                                                                                                  |
| --------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| Transcribe and Summarize Recorded Calls | Switch the analysis on for this company                                                                  |
| Speech-to-Text Model                    | The model name sent to the transcription endpoint, for example `whisper-1`. Shown when the switch is on. |

It also uses three fields of **AI Voice Agent**: **LLM Base URL**, **LLM Model** (which
writes the summary) and **LLM API Key**. The key is optional here: without one, requests
are sent without an `Authorization` header. The API behind the base URL must offer both
`/audio/transcriptions` and `/chat/completions`.

A scheduled job runs every five minutes and handles two calls per run. For each call:

1. If the provider already has a completed transcription of that recording, its text is
   used.
2. Otherwise the stored WAV file is uploaded to `<LLM Base URL>/audio/transcriptions`
   with the Speech-to-Text Model.
3. The transcript is sent to `<LLM Base URL>/chat/completions` with the LLM Model, and
   the reply is stored as the summary.

Which calls are analysed, and the limits:

| Rule            | Value                                                                                                                                                                           |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Calls           | Completed calls with a recording stored in Odoo, created in the last 7 days. Calls answered by an AI agent are excluded; the relay already gives them a transcript and summary. |
| Audio size      | Up to 25 MB. A larger or empty recording is marked "Recording too large or empty" and not sent.                                                                                 |
| Attempts        | 4. A failed attempt is tried again after 15, 30, then 45 minutes; after the fourth failure the call is marked Failed.                                                           |
| Transcript kept | The first 100,000 characters                                                                                                                                                    |
| Summary kept    | The first 8,000 characters                                                                                                                                                      |
| Request timeout | 60 seconds                                                                                                                                                                      |

Switching the analysis on never sends the whole call history: only calls of the last
seven days qualify. The recordings and transcripts of those calls do leave Odoo for the
model API; see [Security model](security.md#recorded-call-analysis).

## 11. CRM

The optional **VoiceML CRM** add-on has no settings. Once it is installed, users who
have both CRM and VoiceML access get **VoiceML Calls**, **Call via Callback** and the
**VoiceML** tab on leads and opportunities, and **Create CRM Lead** on a call. What each
does is described in [VoiceML CRM](../voiceml_crm/README.md) and in the
[User guide](user-guide.md#calls-on-leads-and-opportunities).

## 12. System parameters

| Key                                     | Default    | Meaning                                                                                                                                                                               |
| --------------------------------------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `web.base.url`                          |            | Must be the public `https://` address                                                                                                                                                 |
| `web.base.url.freeze`                   |            | Set to `True` to stop sign-ins from changing the base URL                                                                                                                             |
| `voiceml_connector.max_recording_bytes` | `52428800` | Recordings larger than this are not stored in Odoo, and not played through **Listen**. A value that is not a positive number is ignored: the default applies and a warning is logged. |

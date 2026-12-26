# Configuration

For the administrator setting up a company. Before: [Installation](installation.md) or
[Getting started](getting-started.md). Next: [Upgrading](upgrading.md) or
[Security model](security.md).

Everything is configured per company. The order below is the order that works on a new
installation.

1. [Account](#1-account)
2. [Sync](#2-sync-the-account)
3. [Users](#3-users)
4. [Numbers](#4-numbers)
5. [Caller IDs](#5-caller-ids)
6. [Apps](#6-apps)
7. [The browser phone](#7-the-browser-phone)
8. [SIP](#8-sip)
9. [SMS](#9-sms)
10. [AI voice agents](#10-ai-voice-agents)
11. [Recorded-call analysis](#11-recorded-call-analysis)
12. [CRM](#12-crm)
13. [System parameters](#13-system-parameters)

## Who can configure what

| Who                     | Can                                                                                                                                                                                                                      |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| VoiceML / User          | Use click-to-call and their browser phone, see their own calls, set their own phone and greeting, place AI calls                                                                                                         |
| VoiceML / Administrator | See every call, and manage what is under **VoiceML › Configuration**: numbers, apps (except a Python app's code), caller IDs, menus, queues, agents and the SIP configuration                                            |
| System administrator    | Everything, with all of **Settings › VoiceML**: the account and its keys, **Sync Account**, the browser phone with its recording, video calls and parking, voicemail, SMS, the AI voice agent and recorded-call analysis |

A system administrator is a user whose **Role** is **Administrator** on the user form,
and is a VoiceML administrator automatically. **Settings › VoiceML** opens for nobody
else: a VoiceML administrator who is not a system administrator manages the numbers, the
queues and the rest of **VoiceML › Configuration**, and asks a system administrator to
change a setting or to press **Sync Account**.

A user's **VoiceML Phone** and **Ring Browser Phone** are on the user form, which takes
the right to edit users: a system administrator has it, and so does a user with Odoo's
**Access Rights**. **Ring Browser Phone** is shown to VoiceML administrators only.

The provider, the API host, the LLM base URL, the LLM model, the relay URL, **Transcribe
and Summarize Recorded Calls** and the **Speech-to-Text Model** decide where the API key
and the language model key are sent, or whether call audio goes to the model API at all,
so they are protected like the keys. Changing one of the seven is refused for anyone but
a system administrator, by any route, with "Only system administrators can change the
provider, the API host, the LLM base URL, the relay URL and the transcription of
recorded calls."

## 1. Account

**Settings › VoiceML › Account**

| Field             | Meaning                                                                                                                                                                               |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Voice Provider    | `VoiceTel` or `Twilio`. Selects the [provider profile](provider-profiles.md). System administrators only. A new provider is saved together with that account's SID or key.            |
| API Host          | Filled from the profile when the provider changes; editable. A bare hostname such as `voiceml.voicetel.com`. Requests always use `https`. System administrators only.                 |
| Account SID       | `AC` followed by 32 letters or digits. One account can be linked to one company only.                                                                                                 |
| API Key           | The account's API key. It authenticates REST requests and is the key webhooks are signed with. On Twilio this is the Auth Token. Readable and writable by system administrators only. |
| Fetch Call Prices | Read the price of finished calls every five minutes.                                                                                                                                  |
| Spoken Language   | The language callers hear the built-in prompts in. Empty: the company's own language (that of its contact). See [Spoken language](#spoken-language).                                  |
| Balance           | The last balance read with **Get Balance**.                                                                                                                                           |
| SIP Configuration | **Off** (the default), **Every Hour** or **Every Day**: load the account's SIP configuration by itself. **Loaded** shows when it was last loaded. See [SIP](#8-sip).                  |

Buttons:

- **Sync Account**: see the next section.
- **Get Balance**: reads the account balance and stores it as "amount currency".

Both are for system administrators of the company ("Only system administrators can use
the account.", "You can only use the account of your own companies."), also when called
from outside the settings.

For a Twilio account from first credentials to a test call and text, see
[Starting on Twilio](#starting-on-twilio).

### Spoken language

The add-on's built-in prompts ("Please hold.", "Please leave a message after the tone.",
"Press 1 for Sales.", the goodbyes) are spoken in Spanish, French, German, Portuguese
(Brazil), Italian or Dutch when that is the company's spoken language, and every `<Say>`
Odoo sends then carries the language, so the provider reads it with a voice of that
language. Any other language gets English prompts and no `language` attribute: the
account's default voice, as before.

| Odoo language                         | `language` on `<Say>`                     |
| ------------------------------------- | ----------------------------------------- |
| Spanish (Spain)                       | `es-ES`                                   |
| Any other Spanish (Mexico, Latin Am.) | `es-MX`                                   |
| French; French (CA)                   | `fr-FR`; `fr-CA`                          |
| German, Italian, Dutch                | `de-DE`, `it-IT`, `nl-NL`                 |
| Portuguese (BR)                       | `pt-BR` (Portuguese of Portugal: English) |
| English, or any other language        | none, English prompts                     |

Which voice reads the prompts depends on the provider. This was checked on live calls on
2026-12-25, with each tag on a `<Say>` without a `voice`, as Odoo sends it:

- **Twilio** reads every tag with a voice of that language: the account's default voice
  for the language, set in the Twilio Console's text-to-speech settings.
- **VoiceTel**, with the platform's default speech engine, reads Spanish, French and
  German with a voice of the language. Mexican Spanish gets the voice of Spain and
  Canadian French the voice of France. **Italian, Dutch and Portuguese (Brazil)** are
  read by the English voice, with English pronunciation. No error is reported, and the
  call goes on. A company that speaks one of these three on VoiceTel can set its
  **Spoken Language** to English until VoiceTel has those voices, or ask VoiceTel for a
  speech engine that has them.

- The language must be installed (**Settings › Languages**); one that is deactivated
  speaks English.
- What callers hear is always the company's language, also for a prompt made by a user's
  action (click-to-call, the call check, a failed transfer) and for the prompts the user
  hears on their own phone (the call check, click-to-call, call screening), whatever
  language that user works in.
- A contact created from an unknown caller gets the company's spoken language (English
  when it speaks none of the six).
- Texts administrators write (a menu's welcome and labels, a closed message, a voicemail
  greeting) are spoken as written, in the company's language. A new menu or number
  starts with its default texts in that language. A text left at its default, in English
  or in any of the six (records made before, made before the language changed, or made
  from another company), is spoken in the current language.
- Custom apps' TwiML is sent as the app wrote it. AI voice agents use their own language
  setting.
- Which voice reads a language is the provider's choice: on Twilio, the account's
  text-to-speech settings name a default voice per language.

**Settings › VoiceML › Voicemail**

| Field                | Meaning                                                               |
| -------------------- | --------------------------------------------------------------------- |
| Transcribe Voicemail | Ask the provider to transcribe voicemail recordings. US English only. |

Before anything else works, Odoo's base URL must be public `https://`; see
[Make Odoo reachable](installation.md#make-odoo-reachable).

## 2. Sync the account

**Sync Account** does four things, in this order:

1. **Numbers.** Every phone number on the account becomes a `voiceml.number` record. A
   number that has left the account is deleted in Odoo and named in the result message.
   A number marked **Ignored** is never touched.
2. **Caller IDs.** One caller ID per account number, plus the account's verified
   outgoing caller IDs. Validated entries that are no longer on the account are removed.
3. **Apps.** Each app defined in Odoo is created or updated as an Application on the
   account, with its voice URL pointing at Odoo. An Application of the account that
   already points at the app is used; one that was deleted on the account is created
   again.
4. **SIP.** Domains, extensions and trunks, as **Load SIP Configuration** does; see
   [SIP](#8-sip).

Each list is read whole before Odoo changes anything from it, and a list that does not
end ("The provider's list does not end.") changes nothing. The apps come after
everything that could still fail, and an Application left behind by a failed sync is
found again by its Voice URL and used, not created twice; a second sync of the same
account while one runs is refused ("The account is being synced already.").

Sync is idempotent: running it twice changes nothing the second time. Apart from
registering apps, it never pushes anything to the provider; routing is pushed when you
save a number. It reports one summary notification, which stays on screen if numbers
were removed or part of the SIP configuration could not be loaded.

Sync does not set up the browser phone: its signing key and TwiML App are entered in the
settings; see [The browser phone](#7-the-browser-phone).

Run Sync again after buying or releasing a number, after adding an app, and after
verifying a caller ID outside Odoo.

## 3. Users

Each user sets these under **My Preferences › VoiceML**; whoever may edit users can set
them on the user form (see [Who can configure what](#who-can-configure-what)).

| Field                | Default | Meaning                                                                                                                                                                                                                                                                                                     |
| -------------------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML Phone        | empty   | The user's own phone in E.164 form (`+15551234567`). Calls to a number routed to the user ring this phone. The callback form of click-to-call rings it first. With it set, the browser phone offers to place the user's calls from it; see [Calls from your phone](browser-phone.md#calls-from-your-phone). |
| Ring Timeout         | 20      | Seconds to ring before voicemail. 5 to 600.                                                                                                                                                                                                                                                                 |
| Screen Calls         | on      | The user hears who is calling and presses 1 to accept. Stops a mobile's own voicemail from taking the call.                                                                                                                                                                                                 |
| Do Not Disturb Until | empty   | Until then nothing rings the user: calls to them go to their voicemail, and ring groups, transfers, agent handoffs and colleagues' calls pass them by. A time in the past is not in force. The browser phone's button sets it for an hour.                                                                  |
| Outgoing Caller ID   | empty   | The validated caller ID shown to people the user calls. Empty uses the company default.                                                                                                                                                                                                                     |
| Voicemail Greeting   | empty   | Text spoken to a caller who reaches the user's voicemail (the first 500 characters). Empty uses "Please leave a message after the tone."                                                                                                                                                                    |

A user can choose only a validated caller ID of one of their own companies; anything
else is refused with "Choose a validated caller ID of one of your companies."

A VoiceML administrator who may edit users also finds **Ring Browser Phone** on the
**VoiceML** tab of the user form. It is set per company: select the receiving company
before you change it. With it on, calls to the user ring their browser phone together
with their **VoiceML Phone** when they have one; the first to answer takes the call.
Clear **VoiceML Phone** for browser-only calls. Without either destination, calls go to
voicemail. See [Calls to a user](#calls-to-a-user).

The same tab shows the user's **Extensions**, the SIP extensions whose **User** is this
user; see [SIP](sip.md#extensions).

## 4. Numbers

**VoiceML › Configuration › Numbers**

Numbers are created by Sync, never by hand. On each number choose at most one
destination; a second one is refused with "Route a number to one destination only."

| Field      | Effect                                                                                                                    |
| ---------- | ------------------------------------------------------------------------------------------------------------------------- |
| Ring User  | Ring that user's phone and, with **Ring Browser Phone**, their browser phone, with their screening, timeout and voicemail |
| App        | Run a call-flow app                                                                                                       |
| Agent      | Connect the caller to an AI voice agent                                                                                   |
| Ring Group | Ring several users at once; the first to answer takes the call                                                            |
| Menu       | Play a spoken menu of digit choices                                                                                       |
| Queue      | Put the caller in an inbound queue; see [Inbound queues](#inbound-queues)                                                 |

**Record User Calls** records calls routed to a user from the moment the user answers;
the recording is stored on the call like voicemail.

### Business hours

**Answer Within Hours** routes calls to the number's **Ring User** only inside a weekly
schedule: an opening and a closing hour per weekday (0 to 24) and a timezone. The
default is 9 to 17 from Monday to Friday and closed at the weekend, in the company's
timezone (that of its contact; UTC when it has none). It has no effect on a number
routed to an app, an agent, a ring group, a menu or a queue, except when a queue sends
the caller to its **Fallback User**: that call keeps to the number's schedule.

- Equal opening and closing hours mean closed all day.
- A closing hour earlier than the opening hour means the day closes after midnight: the
  schedule then covers the next morning up to the closing hour.
- **Holidays** replace the weekday's hours for one date, in the number's timezone. Leave
  the hours equal to close the whole day, or give the date its own hours; a closing hour
  earlier than the opening closes after midnight, as on a weekday. A date has one
  holiday, and holidays apply only while **Answer Within Hours** is on.
- An evening that runs past midnight keeps the number open the next morning up to its
  closing hour, also when the next day is a holiday: the holiday's own hours start after
  that.
- When closed, the caller hears the **Message When Closed** (the first 500 characters)
  and the call ends, or goes to the user's voicemail when **When Closed** is set to
  that.
- The schedule is checked first. A closed number plays its message even when its user
  has no VoiceML Phone.

### Ring groups

A **Ring Group** rings every listed user at once, on their VoiceML Phone and, with
**Ring Browser Phone**, on their browser phone (each with their own screening) for
**Rings For** seconds (5 to 600, default 20). If nobody answers, or no member can be
rung, the caller hears the group's **Voicemail Greeting** and can leave one message,
which notifies every member.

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
- In a one-digit **Gather** prompt, `#` is selectable as an option; the terminator is
  disabled for that prompt.
- A user and a submenu chosen in an option must belong to the menu's company.
- **Gather Timeout** is how many seconds the menu waits for a key: 1 to 30, default 5.
- A caller who presses an unknown key hears the **Invalid Message**, then the menu
  again. A caller who presses nothing hears the menu again, three times in all, then
  "Goodbye.".
- A menu that an option opens cannot be deleted; remove the option first. A menu or an
  app cannot move to another company while a number answers with it.
- A user reached through a menu becomes the call's user: the call appears in their call
  list and they get its voicemail notice. Such a call rings with the user's screening
  and voicemail, but without the number's recording or business hours.
- An option whose submenu can no longer be used (it belongs to another company) answers
  "Sorry, this option is not available."

### Records from Calls and SMS

**Create a Record From Calls** requires the number's **Target Model**. It creates a
record for each call to it, whatever the destination (user, app, agent, ring group, menu
or queue): an unknown caller becomes a contact, and the record is linked to both the
contact and the call. The **Create Record** button on a call does the same on demand.
Whoever sets the **Target Model** and **Default Values** must be allowed to create such
records, to set those fields, and to read a record a default points at: the records are
created later for a webhook or an agent, without the caller's rights, and in the call's
company. When the target model has a responsible user (`user_id`, the salesperson of a
lead) and **Default Values** does not set it, a record made for a call or a text message
belongs to the number's **Ring User**, or to nobody when it has none; it never belongs
to the technical user that created it.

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

| Call                             | Caller ID                                                                                                                                          |
| -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| Click-to-call by callback        | The user's Outgoing Caller ID when it is validated and belongs to the current company, else the company's validated default                        |
| Call from the browser phone      | The user's Outgoing Caller ID when it is validated and belongs to the current company, else the company's validated default; checked on every call |
| Outbound agent call              | The company default, else the first account number that is not ignored                                                                             |
| Inbound call forwarded to a user | The provider's default caller ID                                                                                                                   |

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

### Limits

- An app's document is at most 64 KB, Twilio's limit for TwiML. A longer one is hung up
  with a warning; a template stops rendering as soon as it passes the limit.
- In a template, `*` refuses a string or list longer than 64 KB and `**` or `*` an
  integer of more than 4,096 bits; `lipsum` is not available. A template that hits one
  hangs up and logs the error.
- Webhook fields lose the characters XML 1.0 cannot carry before an app sees them.
- There is no time limit. A slow template or a Python loop holds an Odoo worker until
  Odoo's own limits stop it (`limit_time_cpu`, `limit_time_real`, `limit_memory_hard`):
  run Odoo with workers in production.

### Python

A snippet that sets `response` to one element or a list of elements. Besides Odoo's safe
built-ins (`len`, `str`, `range` and the like), it has `E`, the element builder, and
`params`, a copy of the request parameters. **Only system administrators can write a
Python app's code** ("Only system administrators can write a Python app's code."): it
runs on every call with no time limit, like a server action's. VoiceML administrators
can still use, route to and rename an existing Python app.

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

Calls a method on an Odoo model. The method's name must match
`^voiceml_route_[a-z0-9_]{1,50}$`: it starts with `voiceml_route_`, then 1 to 50
lowercase letters, digits or underscores. It receives the parameter dictionary and
returns one element or a list.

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

## 7. The browser phone

The browser phone is a phone panel in the top-right of the web client. The browser runs
the provider's own RTC SDK: the VoiceML RTC SDK, which the connector ships, for a
company using VoiceTel, and Twilio's Voice JavaScript SDK, which the optional
`voiceml_twilio_phone` add-on ships, for a company using Twilio. Both SDKs have the same
API and the same access token, so everything else (the panel, the token, the call
tickets, logging, transfer, conferencing and parking) is one implementation for both
providers. Conferencing needs no additional setting: it uses the same caller ID, tickets
and signed webhooks. Hold is the exception: the VoiceML RTC SDK holds a call in the call
itself, and on Twilio Odoo moves the other party to a hold queue. How it works is
described in [Browser phone](browser-phone.md).

### Setting it up, in order

Before you start: the provider credentials are entered under [Account](#1-account)
(**Voice Provider** chosen, **Account SID** and **API Key** filled in — the Auth Token
on Twilio) and **Sync Account** has been pressed (see
[Sync the account](#2-sync-the-account)) so the account's numbers and validated caller
IDs are in Odoo; Odoo answers on public `https://` with `web.base.url` set to it (see
[Make Odoo reachable](installation.md#make-odoo-reachable)); for a company using Twilio,
`voiceml_twilio_phone` (**VoiceML/TwiML Phone**) is installed **before** switching on
the browser phone, because it ships Twilio's Voice JavaScript SDK and enables the Twilio
SDK profile in the panel — for VoiceTel the connector ships the VoiceML RTC SDK itself
(see [Provider profiles](provider-profiles.md#what-each-profile-changes)); and every
user who will place calls has a caller ID, either their own validated **Outgoing Caller
ID** or the company's default (see [Caller IDs](#5-caller-ids)). For the network, see
[Network](#network).

1. **Give each user the group.** Under **Settings › Users**, open the user and set
   **VoiceML** to **User** (or **Administrator**), which grants
   `voiceml_connector.group_voiceml_user`. Ordinary internal users do not get this group
   by default; users whose **Role** is **Administrator** already have it implicitly
   because the Settings group implies **VoiceML / Administrator**, which implies
   **VoiceML / User**. Without it a user has no browser phone registration and no phone
   icon in the systray. The group is per user; **Ring Browser Phone** in step 5 is per
   company.
2. **Create a signing key on the company's account** and copy its SID and secret. It is
   a second key, not the account API key Odoo uses for REST calls and webhook
   signatures.
3. **Enter it and switch the phone on.** Under **Settings › VoiceML › Browser Phone**,
   enter **Signing Key SID** and **Signing Key Secret**, switch on **Browser Phone** and
   save. Only a system administrator can open that page.
4. **Press Route Browser Calls to Odoo.** Check that **TwiML App SID** is filled and no
   error is shown: with the field empty the button creates the application on the
   account. It points the app's Voice URL and status callback at this Odoo.
5. **Choose who rings in the browser.** On each user's **VoiceML** tab, tick **Ring
   Browser Phone** in each company where the browser should ring, alongside or instead
   of their **VoiceML Phone**. This takes a VoiceML administrator who may edit users.
6. **The user reloads Odoo**, allows the microphone and opens the panel. Check that the
   panel's status line shows **Ready**. Open the audio view (sliders button, tooltip
   "Audio devices and phone checks"), and under **Call check** press **Check calls** to
   run it and see it pass. **Check calls** is shown on both providers once the phone is
   signed in and not in Practice.
7. **Place two calls**: one to a colleague by name, one to an outside number. Check that
   both appear under **VoiceML › Calls**, with a final status and a duration.

After an upgrade rather than a fresh setup, see [Upgrading](upgrading.md).

### Settings

**Settings › VoiceML › Browser Phone**, per company, for system administrators:

| Field              | Meaning                                                                                                                                      |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------- |
| Browser Phone      | Switch the browser phone on for this company                                                                                                 |
| Signing Key SID    | `SK` followed by 32 hexadecimal digits: a signing key (an API key resource) of the company's account. Not the account API key used for REST. |
| Signing Key Secret | The signing key's secret. It signs the users' access tokens and is never sent anywhere. Readable by system administrators only.              |
| TwiML App SID      | `AP` followed by 32 hexadecimal digits: the application the provider asks when a browser places a call                                       |

A SID in any other form is refused with "The signing key SID is SK and the TwiML App SID
is AP, each followed by 32 hexadecimal digits."

**Route Browser Calls to Odoo** sets the TwiML App's Voice URL to
`<base URL>/voiceml/webhook/phone/app` (`POST`), and its status callback to
`<base URL>/voiceml/webhook/call-status` (`POST`), from which a call to a colleague gets
its final status. When **TwiML App SID** is empty, it creates an application named "Odoo
browser phone: _company_" on the account and fills the field. It needs an `https://`
base URL ("Odoo's base URL must use https."). Press it again after the base URL changes,
and after upgrading to 19.0.2.2.0.

To set up the browser phone for a company, follow
[Setting it up, in order](#setting-it-up-in-order). Without a caller ID a call is
refused with "Sync a number, choose a caller ID and use an https base URL first." On a
Twilio company, without `voiceml_twilio_phone` the panel says "The browser phone is not
set up." and **Call** places a click-to-call by callback.

The phone icon appears for every internal user with the VoiceML / User group. The phone
signs in once the company's browser phone is switched on and complete and Odoo's base
URL is `https://`; until then the panel says "The browser phone is not set up." Users
reload the page after a change.

[Practice](browser-phone.md#practice-mode), a simulated phone for training, needs none
of this: every VoiceML user can start it from the panel, also in a company without a
browser phone. Its calls reach nobody and are not logged. There is nothing to configure
for it, and it cannot be switched off.

### Recording

**Settings › VoiceML › Browser Phone › Recording**, per company, for system
administrators. Check the law where you and your callers are before you record.

| Field                      | Meaning                                                                                                                                                                                                                                                                                                                                                                                                  |
| -------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Record Browser Calls       | **Off** (the default): the browser phone records nothing and shows no record button. **User's Choice**: a **Record** button on an active call starts a recording, and **Stop recording** stops it. **Always**: every call placed or answered in the browser, queue pickups included, is recorded from the answer, and cannot be stopped; so is the rest of a call transferred or joined from the browser |
| Tone When Recording Starts | On by default. A short tone to both parties when a recording starts, where the provider can play it: with VoiceTel, not with Twilio. Shown when **Record Browser Calls** is not **Off**                                                                                                                                                                                                                  |

The provider records the user's browser leg, both sides. Each start and stop makes a new
**Browser Recording** on the call, downloaded by the scheduled job like any recording;
they are separate from the number's **Record User Calls**. A call already recorded by
its number's **Record User Calls** shows as recorded by the company, and its user cannot
start a second recording or stop it. Users reload the page after a change. See
[Recording](browser-phone.md#recording).

### Video calls

**Settings › VoiceML › Browser Phone › Video Calls Between Colleagues**, per company,
for system administrators. Off by default, and with VoiceTel only. It adds a **Video
call** button beside a colleague in the browser phone. A video call cannot be recorded,
so none is offered while **Record Browser Calls** is **Always**.

VoiceTel's VoiceML service must act on the `BypassMedia` parameter Odoo sends with such
a call. Where it does not, the call is connected with sound only, and the panel says
that the camera could not be added. Users reload the page after a change. See
[Video calls](browser-phone.md#video-calls).

### Inbound queues

**VoiceML › Configuration › Queues** administers company queues. Each has a name,
agents, **Max Size** (1 to 5000), **Wait Timeout** in seconds (5 to 600), an optional
**Fallback User**, and an active switch. A number's **Queue** destination routes its
inbound calls to that queue; it remains one destination only, like user, ring group,
menu, app and agent. The provider queue is created on first use, and capacity edits are
applied on the next enqueue. No additional browser-phone setting is needed. Queue
company is fixed at creation; to use another company, create a new queue rather than
moving an existing one. See [Inbound queues](browser-phone.md#inbound-queues).

### Call parking

**Settings › VoiceML › Browser Phone › Call Parking**, per company, for system
administrators:

| Field         | Meaning                                                                                                                                                                                        |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Parking Slots | The slots any browser phone user of the company can park a call in, for another to pick it up. 6 by default, at most 20 ("A company has between 0 and 20 parking slots."). 0 turns parking off |

A parked call nobody picks up within three minutes rings the user who parked it, as any
call to them. Each slot is a queue on the account named after the database and the
company, so companies and databases sharing an account do not share slots. Nothing is
pushed to the provider. Users reload the page after a change. See
[Call parking](browser-phone.md#call-parking).

### Calls to a user

**Ring Browser Phone**, on the **VoiceML** tab of the user form (for VoiceML
administrators who may edit users), is set per company. With it on, a call to the user
(a number routed to them, a menu option that dials them, an agent's transfer, a
colleague's transfer or call from the browser phone) rings their browser phone together
with their **VoiceML Phone** when they have one; the first to answer takes the call.
Without a VoiceML Phone the browser alone rings. Screening, the ring timeout, recording,
business hours and holidays, the missed-call notice and voicemail work as for any call
to the user; screening asks to press 1 in the browser too.

It applies only to an active internal user with the VoiceML / User group, in a company
whose browser phone is set up, and not while the user's **Do Not Disturb Until** is in
the future: then nothing rings and calls to them go to their voicemail. The user needs
an open Odoo tab and has to allow the microphone; the phone shows **Ready** once it is
registered. With several tabs open in one browser, one of them holds the phone and the
others show its calls; see [Browser phone](browser-phone.md#several-tabs). A panel that
is already on a call offers a new one as a call waiting, and one with two calls ignores
it, so the user's phone keeps ringing.

### How the browser phone behaves

- **Sign-in.** Odoo gives the browser an access token signed with the company's signing
  key, valid for one hour, and renews it before it expires. The browser never receives
  the signing secret or a password.
- **Sign-in refused.** When the provider refuses the token, the phone stops and shows
  **Sign-in refused** with a **Retry** button. Check the signing key and the TwiML App;
  see [Troubleshooting](troubleshooting.md#the-phone-shows-sign-in-refused).
- **Reconnecting.** After a network loss the SDK reconnects by itself; the phone shows
  **Offline** until it is registered again.
- **Numbers.** The panel dials phone numbers, and colleagues by name. Before it dials a
  number, it asks Odoo to put it in E.164 form, using the company's country as the
  default region.
- **Colleagues.** A name typed in the dial field lists the company's VoiceML users
  first, with their status (On a call, Do not disturb, No phone, or Odoo's Online or
  Away). A colleague is rung like any call to them, and their phone is shown the
  caller's caller ID. The call is logged as an **Internal** call that both users may
  read. It is recorded only under the company's [recording policy](#recording). Nothing
  needs to be configured beyond **Route Browser Calls to Odoo**.
- **Authorisation.** Each call is authorised by Odoo with a single-use ticket that lives
  two minutes. The provider brings the ticket back to the TwiML App's Voice URL, and
  Odoo dials the number and caller ID the ticket names, not what the browser sent.
- **The Call button.** With a registered phone, **Call** on a phone field dials from the
  browser. A field value the phone cannot dial, a phone that is not ready, or a user who
  chose to [place calls from their phone](browser-phone.md#calls-from-your-phone) falls
  back to the callback described in [Click-to-call](call-routing.md#click-to-call).
- **Hold.** In a company using VoiceTel the VoiceML RTC SDK holds the call in the call:
  the same call stays up, the other party may hear the platform's hold music, and after
  **Hold** the user places no other call until it is resumed; **Hold and dial** holds
  the call and frees the keypad for another. In a company using Twilio Odoo moves the
  other party to the user's hold queue through the REST API (one call on hold per user
  and company; after 15 minutes the party leaves the hold), and the user may place
  another call meanwhile. Nothing needs to be configured for either.
- **Transfer.** The panel transfers a live or held call to a phone number or to a
  colleague. Odoo moves the other party's call through the provider's REST API, and only
  for the user's own calls. The colleagues offered are the active VoiceML users of the
  company; Odoo accepts only one who can be rung there (a **VoiceML Phone** or **Ring
  Browser Phone**) and is not in Do Not Disturb. A colleague is rung with their own
  screening, ring timeout and voicemail. When a number does not take the call, a caller
  is offered the transferring user's voicemail; their **Voicemail Greeting** is used. An
  inbound call to a number routed to a user with **Record User Calls** on goes on being
  recorded after the transfer. An attended transfer (**Consult**, then **Transfer**)
  joins the two other parties in a conference of two, through the same API. Nothing
  needs to be configured for either. Mute and the keypad are the SDK's.
- **Parking.** During a call the panel parks the other party in one of the company's
  [parking slots](#call-parking), and any VoiceML user of the company picks it up from
  the **Parked** tab. Odoo moves the other party into the slot's queue through the REST
  API, on both providers, and a pick-up brings it to the taker's browser with a
  single-use ticket; the first to pick up wins.
- **Texts.** The **Messages** tab uses the company's SMS settings: a text from the panel
  is sent as any SMS of the company, through the provider from the **Default SMS
  Number** when **Send SMS via the Voice Provider** is on (see [SMS](#9-sms)), and a
  text comes in through a number's SMS URL, set when its routing is saved. Nothing else
  needs to be configured. Only VoiceML users have conversations.
- **Call log.** The leg to the destination of a call from the browser is logged as an
  outbound call when the provider reports it, on both providers, and its status follows
  the provider's events. On a CRM lead a note that a call was logged is added once.

### Network

- **Odoo** needs no WebSocket port for the browser phone. It serves only the `https`
  webhooks and the panel's requests.
- **With VoiceTel**, browsers need outbound secure WebSocket to VoiceTel's VoiceML edge
  on TCP port 8443 (the SDK finds the account's client domain from the token and
  connects to `wss://<domain>:8443`), and outbound UDP to the platform's media servers.
  VoiceTel provides no TURN relay: a network that blocks outbound UDP has signalling but
  no audio.
- **With Twilio**, Twilio's SDK uses Twilio's own endpoints; see Twilio's network
  connectivity documentation.
- **STUN with VoiceTel.** Browsers discover their public address through two default
  STUN servers, `stun.l.google.com` (UDP port `19302`) and `stun.cloudflare.com` (UDP
  port `3478`), which egress firewalls must allow alongside outbound UDP media. Odoo
  passes no `iceServers` override, so they are the SDK's own defaults. See
  [Browser phone network](browser-phone.md#network) for what they reveal and how they
  behave.

### After an upgrade

The release notes and what to do after each upgrade are in [Upgrading](upgrading.md).
Two concern the browser phone directly: 19.0.2.0.0, after which a company using VoiceTel
sets the phone up again, and 19.0.2.2.0, after which **Route Browser Calls to Odoo** is
pressed again in each company with a phone.

## 8. SIP

**VoiceML › Configuration › SIP**, per company, for VoiceML administrators

It shows the account's SIP domains, extensions, credential lists, IP access lists, IP
records, connection policies and BYOC trunks, and changes them from Odoo. A change made
in Odoo is made at the provider when you save. The browser phone does not need any of
it.

| Where                                                     | What                                                                                                                                                                             |
| --------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **SIP › Load SIP Configuration**                          | Reads the whole SIP configuration of the current company's account into Odoo. It sends nothing.                                                                                  |
| **Sync Account**                                          | Loads it too, after numbers, caller IDs and apps; see [Sync the account](#2-sync-the-account).                                                                                   |
| **SIP Configuration** in **Settings › VoiceML › Account** | **Off** (the default), **Every Hour** or **Every Day**: the scheduled job "VoiceML: load SIP configurations", which runs every hour, loads the company's configuration by itself |
| **SIP › Sync Report**                                     | When each kind of resource was last loaded, what that changed, and what went wrong                                                                                               |

How each resource is set up is described in [SIP](sip.md).

## 9. SMS

**Settings › VoiceML › SMS**

| Field                           | Meaning                                                           |
| ------------------------------- | ----------------------------------------------------------------- |
| Send SMS via the Voice Provider | Route this company's outgoing SMS through the account             |
| Default SMS Number              | The number messages are sent from unless the sender picks another |

**Send From** in the SMS composer is shown only when **Send SMS via the Voice Provider**
is on, and lists only the company's numbers that are not ignored. Synced numbers also
record the provider's SMS and MMS capabilities; outbound picture messages require an
MMS-capable sending number, accept at most ten supported attachments totalling 5 MB, and
are queued so Odoo can serve signed media URLs to the provider. The composer shows
**Attachments** and the browser phone reply box has a paperclip button when **Send SMS
via the Voice Provider** is on.

Details are in [SMS](sms.md).

## 10. AI voice agents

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
Relay URL, the LLM Base URL and the LLM Model.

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

| Field                  | Shown when                                                     | Rule                                 |
| ---------------------- | -------------------------------------------------------------- | ------------------------------------ |
| Interruptible          | the profile honours `interruptible` (both default profiles do) | Any input, Speech, DTMF or None      |
| Speech Timeout (ms)    | the profile honours `speechTimeout` (both default profiles do) | 0 (provider default) or 600 to 5,000 |
| TTS Provider           | speech providers are set per call                              | Google, Amazon or ElevenLabs         |
| Transcription Provider | speech providers are set per call                              | Google or Deepgram                   |

Both default profiles set the speech providers per call. Empty uses the account's own
provider. On VoiceTel a provider chosen here needs the account's credentials for it;
without them the account's own provider speaks or listens instead, and the call goes on.
**Google** speech also needs the Cloud Text-to-Speech API enabled in the account's
Google project, or the agent's session fails at its first reply (error 64112) and the
caller hears the agent's failure path.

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

## 11. Recorded-call analysis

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

A scheduled job runs every five minutes. It takes two calls at a time and starts again
at once while more wait, so every pending call is handled back to back. Each call's
attempt is counted, and saved, before anything is sent: a job stopped half way (for
example by the worker's time limit) does not send the same call again at once. For each
call:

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
| Request timeout | 60 seconds for each phase of a request (connecting, sending, reading); a large upload can take longer in all                                                                    |

Switching the analysis on never sends the whole call history: only calls of the last
seven days qualify. The recordings and transcripts of those calls do leave Odoo for the
model API; see [Security model](security.md#recorded-call-analysis).

## 12. CRM

The optional **VoiceML CRM** add-on has no settings. Once it is installed, users who
have both CRM and VoiceML access get **VoiceML Calls**, **Call via Callback** and the
**VoiceML** tab on leads and opportunities, and **Create CRM Lead** on a call. What each
does is described in [VoiceML CRM](../voiceml_crm/README.md) and in the
[User guide](user-guide.md#calls-on-leads-and-opportunities).

## 13. System parameters

| Key                                     | Default    | Meaning                                                                                                                                                                               |
| --------------------------------------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `web.base.url`                          |            | Must be the public `https://` address                                                                                                                                                 |
| `web.base.url.freeze`                   |            | Set to `True` to stop sign-ins from changing the base URL                                                                                                                             |
| `voiceml_connector.max_recording_bytes` | `52428800` | Recordings larger than this are not stored in Odoo, and not played through **Listen**. A value that is not a positive number is ignored: the default applies and a warning is logged. |

## Starting on Twilio

For a team deploying with Twilio rather than VoiceTel, from first credentials to a test
call and text. Only the Twilio settings and differences are covered here; for profile
keys see [Provider profiles](provider-profiles.md).

**Base URL first.** Set `web.base.url` to the public `https://` address and
`web.base.url.freeze` to `True` as in
[Make Odoo reachable](installation.md#make-odoo-reachable). Without `https://`, saving a
number's routing is refused with "Odoo's base URL must use https for the voice
provider."

**Provider and credentials.** Under **Settings › VoiceML › Account** (system
administrators only), set **Voice Provider** to **Twilio**: **API Host** fills in as
`api.twilio.com` from the profile (editable, system administrators only). Enter:

- **Account SID**: the Twilio Account SID (`AC` followed by 32 letters or digits). One
  account links to one company only.
- **API Key**: the Twilio **Auth Token**, not an API key SID and secret. Odoo uses it
  for HTTP Basic REST authentication and to verify `X-Twilio-Signature` webhooks. Both
  fields are readable and writable by system administrators only (see
  [Secrets](security.md#secrets)).

**SMS.** Under **Settings › VoiceML › SMS**, switch on **Send SMS via the Voice
Provider** and choose a synced **Default SMS Number**. The switch wins over Odoo's
`sms_twilio` provider when both are set; see [SMS](sms.md#enabling). Inbound replies
follow [Inbound routing](sms.md#inbound-routing).

**Browser phone add-on.** Install **VoiceML/TwiML Phone** (`voiceml_twilio_phone`)
beside `voiceml_connector` for the Twilio browser phone; it ships Twilio's Voice
JavaScript SDK (see [Install the modules](installation.md#install-the-modules)). Without
it, the panel says "The browser phone is not set up." and **Call** places a
click-to-call by callback.

**Browser phone setup and TwiML App.** Follow
[Setting it up, in order](#setting-it-up-in-order), with two Twilio specifics:

- Step 2's **Signing Key SID** (`SK` and 32 hexadecimal digits) and **Signing Key
  Secret** come from a Twilio API key resource on the account, not the Auth Token. The
  secret signs access tokens and never leaves Odoo.
- Step 4's **Route Browser Calls to Odoo** sets the TwiML App's Voice URL to
  `<base URL>/voiceml/webhook/phone/app` and status callback to
  `<base URL>/voiceml/webhook/call-status`, both `POST` (creating the app if **TwiML App
  SID** is empty). Press it again whenever `web.base.url` changes.

**Number and SMS webhooks.** Saving a destination on a number in **VoiceML ›
Configuration › Numbers** pushes its three `POST` URLs to Twilio at once; see
[What is pushed to the provider](#what-is-pushed-to-the-provider). Setting them by hand
in Twilio's console instead, on your `https://` base URL use `/voiceml/webhook/number`
(Voice URL), `/voiceml/webhook/call-status` (status callback) and `/voiceml/webhook/sms`
(SMS URL), each `POST`.

Outbound receipts need no static URL at Twilio: Odoo passes a per-message callback
`/voiceml/webhook/sms-status/<uuid>` (`POST`) on each SMS it sends, with a new `<uuid>`
per message. See [Sending](sms.md#sending) and
[Delivery receipts](sms.md#delivery-receipts).

**What is different on Twilio.**

- **SIP:** domains, credentials, extensions, IP access lists, trunking and BYOC load and
  save from Odoo on Twilio too (see [SIP](#8-sip) and [SIP](sip.md)), and extensions are
  called from the browser phone, rung with their user and route their own calls through
  Odoo. A desk phone's call goes through Odoo, on both providers, only from a domain
  that admits calls by credentials alone, without an IP access list. VoiceTel only:
  **Activation Code** provisioning and **Registered** device status. Odoo calls do not
  go out over a BYOC trunk; on Twilio enter extension, domain and password in the phone.
  See [Out of scope by design](limitations.md#out-of-scope-by-design).
- **Hold:** a hold queue moved through the API, not in-call hold: one call on hold per
  user and company (up to 15 minutes), no switching between two live calls and no **Hold
  and dial**. A browser recording ends when its call enters the hold queue. See
  [Calls](limitations.md#calls).
- **Recording tone and video:** **Tone When Recording Starts** is shown, but Twilio is
  never sent `PlayBeep=true`, so no tone plays; Odoo speaks no notice, so give notice in
  a greeting or script where required. Video calls between colleagues are not offered.
  See [Recording](#recording) and [Video calls](#video-calls).
- **AI agents:** `press_keys`, `switch_language`, **Interruptible** and **Speech Timeout
  (ms)** are available with both providers when the profile honours them, and so are the
  per-agent **TTS Provider** and **Transcription Provider**; see
  [What each profile changes](provider-profiles.md#what-each-profile-changes).

**Verify the deployment.**

1. **Balance and reachability.** With **Voice Provider**, **Account SID**, **API Key**
   and `https://` `web.base.url` saved (see [Account](#1-account)), press **Get
   Balance**: **Balance** fills.
   `curl -i -X POST https://<public-host>/voiceml/webhook/number` returns an empty
   **403** (a **404** means wrong database routing; see
   [step 2 of Getting started](getting-started.md#2-make-odoo-reachable)).
2. **Sync Account.** Press **Sync Account**: numbers appear under **VoiceML ›
   Configuration › Numbers**, caller IDs under **VoiceML › Configuration › Caller IDs**,
   and apps are registered.
3. **Inbound call.** Route a number to your user via **Ring User** and save (pushing its
   URLs to Twilio). Call it from another phone: it rings and appears in **VoiceML ›
   Calls** with final status and duration.
4. **Test SMS.** With **Send SMS via the Voice Provider** and **Default SMS Number**
   set, send a text per [Sending](sms.md#sending) and check the receipt updates its
   status ([Delivery receipts](sms.md#delivery-receipts)). Reply from the receiving
   phone and confirm the reply lands on the expected record or conversation.
5. **Browser phone.** After [Setting it up, in order](#setting-it-up-in-order), reload
   Odoo: the panel shows **Ready**. Under the audio view's **Call check** press **Check
   calls** and see it pass. Place a browser call and check it in **VoiceML › Calls**.
   With **Ring Browser Phone** ticked, also call a number routed to you, answer in the
   browser, and try hold and resume.

If webhooks answer `403`, `web.base.url` differs from the public address Twilio called,
**API Key** is not the Auth Token, or `AccountSid` is not the company's **Account SID**
(sub-accounts are refused). See
[Every webhook answers 403](troubleshooting.md#every-webhook-answers-403).

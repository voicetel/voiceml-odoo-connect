# Data model

The models the module adds, and the fields it adds to standard models. Technical names
are given so they can be used in domains, automation rules and code.

```mermaid
erDiagram
    res_company ||--o{ voiceml_number : owns
    res_company ||--o{ voiceml_app : owns
    res_company ||--o{ voiceml_caller_id : owns
    res_company ||--o{ voiceml_agent : owns
    res_company ||--o{ voiceml_call : owns
    res_company ||--o{ voiceml_menu : owns
    res_company ||--o{ voiceml_sip_domain : owns
    voiceml_number }o--o| res_users : "rings"
    voiceml_number }o--o{ res_users : "rings as a group"
    voiceml_number }o--o| voiceml_app : "runs"
    voiceml_number }o--o| voiceml_agent : "connects"
    voiceml_number }o--o| voiceml_menu : "plays"
    voiceml_menu ||--o{ voiceml_menu_option : "offers"
    voiceml_sip_credential }o--|| voiceml_sip_credential_list : "belongs to"
    voiceml_sip_credential }o--o| voiceml_sip_domain : "registers on"
    voiceml_sip_credential }o--o| res_users : "is the extension of"
    voiceml_agent }o--o{ voiceml_agent_tool : "enables"
    voiceml_agent }o--o{ res_users : "hands off to"
    voiceml_call }o--o| res_partner : "contact"
    voiceml_call }o--o| res_users : "user"
    voiceml_call }o--o| voiceml_agent : "agent"
    voiceml_call }o--o{ res_users : "ring group members"
    res_users }o--o| voiceml_caller_id : "presents"
```

## `voiceml.number`: phone numbers

Created and removed by Sync. Record name: the number.

| Field                     | Type                     | Notes                                                                                                     |
| ------------------------- | ------------------------ | --------------------------------------------------------------------------------------------------------- |
| `phone`                   | Char, required           | E.164. Read-only.                                                                                         |
| `sid`                     | Char, required, unique   | `PN…`. Read-only.                                                                                         |
| `friendly_name`           | Char                     | From the provider. Read-only.                                                                             |
| `company_id`              | Many2one res.company     | Required                                                                                                  |
| `ignored`                 | Boolean                  | Leave this number's configuration alone                                                                   |
| `user_id`                 | Many2one res.users       | Ring User. Internal users of the number's company only.                                                   |
| `app_id`                  | Many2one voiceml.app     | Same company                                                                                              |
| `agent_id`                | Many2one voiceml.agent   | Same company                                                                                              |
| `menu_id`                 | Many2one voiceml.menu    | Same company. Routes the number to a spoken menu.                                                         |
| `ring_user_ids`           | Many2many res.users      | Ring group members; at most 10, all of the number's company                                               |
| `ring_timeout`            | Integer                  | Rings For: seconds the group rings. 5 to 600, default 20.                                                 |
| `ring_greeting`           | Text                     | Group voicemail greeting. Default "No one is available right now. Please leave a message after the tone." |
| `record_calls`            | Boolean                  | Record User Calls: record calls routed to a user                                                          |
| `call_record`             | Boolean                  | Create a Record From Calls: create a target record for each call                                          |
| `business_hours`          | Boolean                  | Answer Within Hours: answer calls to the user only inside the schedule                                    |
| `business_hours_tz`       | Selection, required      | Timezone of the schedule. Default `UTC`.                                                                  |
| `open_mon` … `open_sun`   | Float                    | Opening hour per weekday, 0 to 24. Default 9 on Monday to Friday, 0 on Saturday and Sunday.               |
| `close_mon` … `close_sun` | Float                    | Closing hour per weekday, 0 to 24. Default 17 on Monday to Friday, 0 on Saturday and Sunday.              |
| `holiday_ids`             | One2many voiceml.holiday | Dates on which the weekday's hours do not apply, while `business_hours` is on                             |
| `closed_action`           | Selection, required      | When Closed: `message` (default) or `voicemail`                                                           |
| `closed_message`          | Text                     | Message When Closed. Default "We are closed right now. Please call back during business hours."           |
| `target_model_id`         | Many2one ir.model        | Target of inbound SMS and of records from calls; a model with a chatter                                   |
| `target_defaults`         | Text                     | Python dictionary literal of default values                                                               |

The weekday suffixes are `mon`, `tue`, `wed`, `thu`, `fri`, `sat`, `sun`. Equal opening
and closing hours mean closed that day; a closing hour below the opening hour means the
day runs past midnight. A holiday replaces the weekday's hours for its date.

Constraints: valid phone and SID; at most one of `user_id`, `app_id`, `agent_id`,
`menu_id` and a non-empty `ring_user_ids`; the agent, the user and every ring-group
member belong to the number's company; a ring group has at most 10 members.

## `voiceml.holiday`: a date with its own schedule

Created and removed by a VoiceML administrator on the number's form. Record name: the
occasion and the date.

| Field       | Type                    | Notes                                                                      |
| ----------- | ----------------------- | -------------------------------------------------------------------------- |
| `number_id` | Many2one voiceml.number | Required. The number whose schedule the date replaces.                     |
| `name`      | Char                    | Occasion                                                                   |
| `date`      | Date, required          | A calendar date in the number's timezone. One holiday per number and date. |
| `open`      | Float                   | Opening hour, 0 to 24. Default 0.                                          |
| `close`     | Float                   | Closing hour, 0 to 24. Default 0. Equal to `open`: closed all day.         |

The hours follow the weekday's rules: equal hours close the day, and a closing hour
below the opening hour closes after midnight. Without hours, a holiday has no evening
that runs past midnight.

## `voiceml.sip.domain`, `.credential.list`, `.credential`: extensions

SIP domains (`SD…`), credential lists (`CL…`) and credentials (`CR…`) are created and
removed by Sync. A credential is a user's extension: a username plus a password that
only system administrators can read, mapped to a user and a domain.

`voiceml.sip.domain`:

| Field           | Type                 | Notes                                                         |
| --------------- | -------------------- | ------------------------------------------------------------- |
| `sid`           | Char                 | `SD…`. Read-only.                                             |
| `domain_name`   | Char, required       | The registration domain, a bare hostname. Unique per company. |
| `friendly_name` | Char                 | Changing it renames the domain at the provider                |
| `company_id`    | Many2one res.company | Required                                                      |

`voiceml.sip.credential.list`:

| Field            | Type                            | Notes                  |
| ---------------- | ------------------------------- | ---------------------- |
| `sid`            | Char                            | `CL…`. Read-only.      |
| `friendly_name`  | Char, required                  |                        |
| `company_id`     | Many2one res.company            | Required               |
| `credential_ids` | One2many voiceml.sip.credential | The list's credentials |

`voiceml.sip.credential`:

| Field                | Type                                 | Notes                                                                                                        |
| -------------------- | ------------------------------------ | ------------------------------------------------------------------------------------------------------------ |
| `sid`                | Char                                 | `CR…`. Read-only.                                                                                            |
| `username`           | Char, required                       | Up to 64 letters, digits, `.`, `_` and `-`. Read-only.                                                       |
| `password`           | Char                                 | System administrators only. Set by **Rotate Password**; cleared when the extension is given to another user. |
| `credential_list_id` | Many2one voiceml.sip.credential.list | Required; same company                                                                                       |
| `domain_id`          | Many2one voiceml.sip.domain          | Same company                                                                                                 |
| `user_id`            | Many2one res.users                   | Extension User. One extension per user and company.                                                          |
| `company_id`         | Many2one res.company                 | Required                                                                                                     |

Methods: `voiceml.sip.domain.action_push()` is **Route Calls**: it pushes the domain's
voice URL (`/voiceml/webhook/sip`) so SIP calls to its extensions reach Odoo.
`voiceml.sip.credential.action_rotate_password()` is **Rotate Password**. Both need
write access, which only VoiceML administrators have.

## `voiceml.menu` and `voiceml.menu.option`: spoken menus

A menu is a spoken call flow: a welcome message and a list of digit options. Each option
has exactly one destination: a user, a number, another menu, or hang-up.

`voiceml.menu`:

| Field        | Type                         | Notes                                                         |
| ------------ | ---------------------------- | ------------------------------------------------------------- |
| `name`       | Char, required               |                                                               |
| `company_id` | Many2one res.company         | Required                                                      |
| `welcome`    | Text, required               | Welcome Message. Default "Thanks for calling."                |
| `invalid`    | Text                         | Invalid Message. Default "Sorry, that is not a valid option." |
| `timeout`    | Integer                      | Gather Timeout in seconds, 1 to 30. Default 5.                |
| `option_ids` | One2many voiceml.menu.option | The digit choices                                             |

`voiceml.menu.option`:

| Field        | Type                            | Notes                                          |
| ------------ | ------------------------------- | ---------------------------------------------- |
| `menu_id`    | Many2one voiceml.menu, required | Deleting the menu deletes its options          |
| `digit`      | Char, required                  | One of `0-9`, `*`, `#`; unique within the menu |
| `label`      | Char, required                  | Spoken as "Press _digit_ for _label_."         |
| `user_id`    | Many2one res.users              | Dial a User; a user of the menu's company      |
| `phone`      | Char                            | Dial a Number; E.164                           |
| `submenu_id` | Many2one voiceml.menu           | Go to a Menu; a menu of the same company       |
| `action`     | Selection                       | `hangup`                                       |

Constraints: exactly one of `user_id`, `phone`, `submenu_id` and `action` per option;
one option per key in a menu.

## `voiceml.app`: call-flow apps

| Field             | Type                 | Notes                                                               |
| ----------------- | -------------------- | ------------------------------------------------------------------- |
| `name`            | Char, required       |                                                                     |
| `company_id`      | Many2one res.company | Required                                                            |
| `app_type`        | Selection            | `markup`, `python`, `method`. Default `markup`.                     |
| `markup`          | Text                 | Jinja2 TwiML template                                               |
| `code`            | Text                 | Python snippet                                                      |
| `method_model_id` | Many2one ir.model    | For `method` apps                                                   |
| `method_name`     | Char                 | Must match `^voiceml_route_[a-z0-9_]{1,50}$` and exist on the model |
| `sid`             | Char                 | The remote Application's SID. Read-only.                            |

## `voiceml.caller.id`: caller IDs

Record name: the number.

| Field             | Type                 | Notes                                                     |
| ----------------- | -------------------- | --------------------------------------------------------- |
| `phone`           | Char, required       | E.164; formatted when the record is created               |
| `name`            | Char                 | A label                                                   |
| `company_id`      | Many2one res.company | Required                                                  |
| `kind`            | Selection            | `did` (Account Number) or `external`. Default `external`. |
| `sid`             | Char                 | Provider SID. Read-only.                                  |
| `state`           | Selection            | `new`, `pending` (Calling), `validated`, `failed`         |
| `validation_code` | Char                 | Shown while a verification is pending                     |
| `is_default`      | Boolean              | One validated default per company                         |

Constraints: unique per (company, phone); the number cannot be changed once verification
has started; only a validated entry can be the default, one per company.

## `voiceml.call`: the call log

Record name: the Call SID. Newest first. Every field is read-only; calls are written by
webhooks, by click-to-call, by the browser-call job, by the analysis job and by the
relay.

| Field                  | Type                   | Notes                                                                                                   |
| ---------------------- | ---------------------- | ------------------------------------------------------------------------------------------------------- |
| `sid`                  | Char, required, unique | `CA…`                                                                                                   |
| `parent_sid`           | Char                   | Reserved for the parent call's SID                                                                      |
| `company_id`           | Many2one res.company   | Required                                                                                                |
| `direction`            | Selection              | `inbound`, `outbound`                                                                                   |
| `from_number`          | Char                   | E.164, or empty when the provider sent something else                                                   |
| `to_number`            | Char                   | Same                                                                                                    |
| `partner_id`           | Many2one res.partner   | Matched on the other party's number; on an outbound agent call, the contact the call was placed for     |
| `user_id`              | Many2one res.users     | The user rung, the user reached through a menu, or who placed the call                                  |
| `ring_user_ids`        | Many2many res.users    | The ring-group members this call rang; each of them may read the call                                   |
| `status`               | Selection              | `queued`, `initiated`, `ringing`, `in-progress`, `completed`, `busy`, `failed`, `no-answer`, `canceled` |
| `date_end`             | Datetime               | When the final status arrived                                                                           |
| `duration`             | Integer                | Seconds                                                                                                 |
| `price`                | Float (12, 5)          | Stored as a positive amount                                                                             |
| `price_unit`           | Char                   | Currency code                                                                                           |
| `price_done`           | Boolean                | The price has been read, or given up                                                                    |
| `price_tries`          | Integer                | Polls that found no price yet; given up at 12                                                           |
| `recording_sid`        | Char                   | `RE…`                                                                                                   |
| `recording_id`         | Many2one ir.attachment | The downloaded recording                                                                                |
| `recording_requested`  | Boolean                | The provider was asked to record this agent call                                                        |
| `audio_skipped`        | Boolean                | Recording Skipped: its download failed or it was too large                                              |
| `audio_tries`          | Integer                | Recording Tries: failed downloads of the recording; given up at 5                                       |
| `voicemail_sid`        | Char                   | `RE…`                                                                                                   |
| `voicemail_id`         | Many2one ir.attachment | The downloaded voicemail                                                                                |
| `voicemail_skipped`    | Boolean                | The voicemail's download failed or it was too large                                                     |
| `voicemail_tries`      | Integer                | Failed downloads of the voicemail; given up at 5                                                        |
| `voicemail_transcript` | Text                   | The provider's transcription of the voicemail                                                           |
| `agent_id`             | Many2one voiceml.agent | Set on agent calls                                                                                      |
| `handoff_target_id`    | Many2one res.users     | Who the agent transferred to                                                                            |
| `agent_outcome`        | Selection              | `completed`, `hangup`, `transfer`, `machine`, `max_duration`, `max_turns`, `idle`, `error`              |
| `relay_finished_at`    | Datetime               | When the relay delivered the session's result                                                           |
| `transcript`           | Text                   | From the relay on an agent call; from the analysis job on a recorded call                               |
| `summary`              | Text                   | Same                                                                                                    |
| `analysis_state`       | Selection              | Recorded-call analysis: empty (not attempted), `pending`, `completed`, `failed`, `skipped`              |
| `analysis_attempts`    | Integer                | Failed analysis attempts; `failed` at 4                                                                 |
| `analysis_retry_at`    | Datetime               | Earliest time of the next attempt                                                                       |
| `record_model_id`      | Many2one ir.model      | The linked record's model                                                                               |
| `record_res_id`        | Integer                | The linked record's id                                                                                  |

The three `analysis_*` fields and the job that fills them come from the abstract model
`voiceml.recording.analysis.mixin`, which `voiceml.call` inherits. It holds the part of
the call log that talks to the model API, and `voiceml.call` is its only user.

Public methods:

| Method                                                      | Use                                                                                                                                                                                                                                       |
| ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `action_click_to_call(number)`                              | Place a click-to-call by callback for the current user                                                                                                                                                                                    |
| `action_track_browser_call(call_id, number, lead_id=False)` | Called by the browser phone after it sent a call: queues the call until the provider confirms it. Returns `False` when the call cannot be logged.                                                                                         |
| `action_twilio_browser_call(number, lead_id=False)`         | With `voiceml_twilio_phone`. Authorizes one call from the browser on a Twilio company: formats the number, checks the caller ID and the record the call was placed from, and returns `{ticket, to}`, or `False` when the transport is off |
| `action_listen()`                                           | Open the live audio URL of whichever audio was not downloaded                                                                                                                                                                             |
| `action_create_record()`                                    | Create a record of the number's target model and link it; on a linked call, open the linked record                                                                                                                                        |
| `action_open_record()`                                      | Open the linked record, after checking the user may read it                                                                                                                                                                               |
| `voiceml_relay_verify/start/tool/finish`                    | The relay's methods; see [Webhook reference](webhooks.md#relay-facing-methods)                                                                                                                                                            |

`voiceml_crm` adds no fields to `voiceml.call`. It adds the method
`action_voiceml_create_lead()` (**Create CRM Lead**), links an ending call to its
matching lead, and logs the call's one-line note on the linked lead.

## `voiceml.browser.call`: browser calls waiting to be confirmed

One row per call placed from the browser phone that the provider has not confirmed yet.
Rows are written by `voiceml.call.action_track_browser_call` and removed by the
**confirm browser calls** job, which turns a confirmed call into a `voiceml.call`. Only
system administrators have access to the model.

| Field                 | Type                   | Notes                                                                                       |
| --------------------- | ---------------------- | ------------------------------------------------------------------------------------------- |
| `sid`                 | Char, required, unique | The Call SID the provider will give the call, derived from the SIP Call-ID                  |
| `company_id`          | Many2one res.company   | Required                                                                                    |
| `user_id`             | Many2one res.users     | Required. Who placed the call.                                                              |
| `address`             | Char, required         | The extension's address, `<username>@<domain>`                                              |
| `presented_caller_id` | Char                   | The credential list's caller ID, when it is an E.164 number                                 |
| `destination`         | Char, required         | The number dialled, E.164                                                                   |
| `lead_id`             | Integer                | The lead the call was started from, when `voiceml_crm` is installed                         |
| `next_check`          | Datetime, required     | When the provider is asked next                                                             |
| `tries`               | Integer                | Lookups the provider answered with "not found"; each one doubles the wait, up to 60 minutes |

## `voiceml.twilio.call`: dial tickets for calls from the browser on Twilio

With the `voiceml_twilio_phone` add-on. One row per call a user is about to place from
the browser. `voiceml.call.action_twilio_browser_call(number, lead_id=False)` writes it
and answers the browser with its ticket and nothing else. Only system administrators
have access to the model. See [Twilio browser phone](twilio-browser-phone.md).

| Field             | Type                   | Notes                                                                                  |
| ----------------- | ---------------------- | -------------------------------------------------------------------------------------- |
| `ticket`          | Char, required, unique | 32 random characters; what the browser sends back through Twilio                       |
| `company_id`      | Many2one res.company   | Required                                                                               |
| `user_id`         | Many2one res.users     | Required. Who asked for the call                                                       |
| `destination`     | Char, required         | The number dialled, E.164                                                              |
| `caller_id`       | Char, required         | The caller ID the destination sees                                                     |
| `record_model_id` | Many2one ir.model      | The type of the record the call was placed from                                        |
| `record_res_id`   | Integer                | That record                                                                            |
| `parent_sid`      | Char, unique           | The browser's own leg, once the ticket has been used                                   |
| `call_sid`        | Char                   | The leg to the destination, once Twilio has reported it; it becomes the `voiceml.call` |
| `done`            | Boolean                | The dial is over, or Twilio reported its outcome                                       |
| `create_date`     | Datetime               | A ticket is refused after two minutes; rows older than a day are removed               |

## `voiceml.agent`: AI voice agents

Archivable.

| Field                    | Type                         | Notes                                                      |
| ------------------------ | ---------------------------- | ---------------------------------------------------------- |
| `name`                   | Char, required               |                                                            |
| `active`                 | Boolean                      |                                                            |
| `company_id`             | Many2one res.company         | Required                                                   |
| `language`               | Char, required               | BCP-47. Default `en-US`.                                   |
| `voice`                  | Char                         | Up to 100 characters                                       |
| `welcome_greeting`       | Text, required               | Up to 500 characters; must disclose an AI                  |
| `system_prompt`          | Text, required               | Up to 20,000 characters                                    |
| `tool_ids`               | Many2many voiceml.agent.tool | Enabled tools                                              |
| `handoff_user_ids`       | Many2many res.users          | Handoff targets                                            |
| `max_duration`           | Integer                      | Seconds, 10–14,400. Default 600.                           |
| `max_turns`              | Integer                      | 1–100. Default 30.                                         |
| `record_call`            | Boolean                      |                                                            |
| `target_model_id`        | Many2one ir.model            | Record target for `create_record`                          |
| `target_defaults`        | Text                         | Default values for created records                         |
| `call_start`, `call_end` | Float                        | Calling window hours, 0–24. Default 9 and 17.              |
| `call_timezone`          | Selection                    | Default `UTC`                                              |
| `call_use_partner_tz`    | Boolean                      | Check the window in the contact's timezone when it has one |
| `interruptible`          | Selection                    | `any`, `speech`, `dtmf`, `none`. Default `any`.            |
| `speech_timeout`         | Integer                      | Milliseconds; 0 or 600–5,000                               |
| `tts_provider`           | Selection                    | `Google`, `Amazon`, `ElevenLabs`                           |
| `transcription_provider` | Selection                    | `Google`, `Deepgram`                                       |
| `per_call_provider`      | Boolean, computed            | The profile sets speech providers per call                 |
| `extended_relay`         | Boolean, computed            | The profile honours every relay attribute                  |

## `voiceml.agent.tool`: the tool list

Seeded with nine records; `key` is unique.

| Field         | Type           |
| ------------- | -------------- |
| `key`         | Char, required |
| `name`        | Char, required |
| `description` | Text           |

## `voiceml.target.mixin`

An abstract model shared by numbers and agents: `target_model_id`, `target_defaults`,
and the validation of the defaults. The target must be a model with a chatter. The
defaults are a dictionary literal whose keys are fields of the target model and whose
values are plain: text, numbers, booleans or `None`.

| Field of the target model                                         | Accepted                |
| ----------------------------------------------------------------- | ----------------------- |
| A stored field with a plain value                                 | Yes                     |
| A many2one                                                        | Yes, as the record's id |
| A stored computed field that is editable                          | Yes                     |
| A computed field that is read-only, or a field that is not stored | No                      |
| A one2many, many2many or binary field                             | No                      |
| `id`, `create_uid`, `create_date`, `write_uid`, `write_date`      | No                      |

## Fields added to standard models

### `res.company`

| Field                           | Type                             | Notes                                                                                                                   |
| ------------------------------- | -------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `voiceml_provider`              | Selection, required              | `voiceml` or `twilio`. Default `voiceml`. Changed by system administrators only.                                        |
| `voiceml_api_host`              | Char, computed, stored, editable | From the profile. Changed by system administrators only.                                                                |
| `voiceml_account_sid`           | Char, unique                     |                                                                                                                         |
| `voiceml_api_key`               | Char                             | System administrators only                                                                                              |
| `voiceml_relay_url`             | Char                             | `wss://`. Changed by system administrators only.                                                                        |
| `voiceml_llm_url`               | Char                             | `https://`. Changed by system administrators only.                                                                      |
| `voiceml_llm_model`             | Char                             |                                                                                                                         |
| `voiceml_llm_key`               | Char                             | System administrators only                                                                                              |
| `voiceml_analyze_calls`         | Boolean                          | Transcribe and Summarize Recorded Calls                                                                                 |
| `voiceml_speech_model`          | Char                             | Speech-to-Text Model                                                                                                    |
| `voiceml_fetch_prices`          | Boolean                          |                                                                                                                         |
| `voiceml_balance`               | Char                             | Read-only                                                                                                               |
| `voiceml_transcribe_voicemail`  | Boolean                          | Transcribe Voicemail                                                                                                    |
| `voiceml_sms`                   | Boolean                          | Send SMS via VoiceML                                                                                                    |
| `voiceml_sms_number_id`         | Many2one voiceml.number          | Default SMS Number                                                                                                      |
| `voiceml_twilio_phone_enabled`  | Boolean                          | With `voiceml_twilio_phone`. Twilio Browser Transport. System administrators only                                       |
| `voiceml_twilio_signing_sid`    | Char                             | With `voiceml_twilio_phone`. Twilio API key SID. System administrators only                                             |
| `voiceml_twilio_signing_secret` | Char                             | With `voiceml_twilio_phone`. Twilio API key secret, not copied when a company is duplicated. System administrators only |
| `voiceml_twilio_phone_app_sid`  | Char                             | With `voiceml_twilio_phone`. TwiML App SID. System administrators only                                                  |

Each has a related field of the same name on `res.config.settings`.

### `res.users`

Readable and writable by the user themselves.

| Field                  | Type                       | Default |
| ---------------------- | -------------------------- | ------- |
| `voiceml_phone`        | Char                       |         |
| `voiceml_ring_timeout` | Integer                    | 20      |
| `voiceml_caller_id_id` | Many2one voiceml.caller.id |         |
| `voiceml_greeting`     | Text                       |         |
| `voiceml_screen`       | Boolean                    | True    |

`voiceml_caller_id_id` accepts only a validated caller ID of one of the user's
companies.

`voiceml_ring_sip` is an administrator-only, company-dependent Boolean. On VoiceML, it
adds the user's mapped SIP extension to direct calls. It defaults to off.

With `voiceml_twilio_inbound`, `voiceml_ring_browser` (Boolean, company-dependent) is
set by a VoiceML administrator, not by the user: on a Twilio company it makes calls
routed to the user ring their browser as well.

Public methods, all for the browser phone and all limited to VoiceML users:

| Method                          | Use                                                                                                                                                                                                                                            |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `voiceml_webphone()`            | The current user's own registration values (`username`, `password`, `domain`, `wss_url`) in the current company, and nothing else. Empty when the user has no extension with a domain and a stored password.                                   |
| `voiceml_dial_number(number)`   | What the browser phone dials for `number`: the E.164 form of a phone number, formatted from the company's country; an extension of up to six digits as it is; `False` for anything else.                                                       |
| `voiceml_twilio_registration()` | With `voiceml_twilio_phone`. What the browser phone on a Twilio company needs to register: `{provider, token}`, a five-minute access token for the user and the company, or `{}` and `{provider}` alone when there is nothing to register with |

### `res.partner`

| Field                        | Type      | Notes                |
| ---------------------------- | --------- | -------------------- |
| `voiceml_ai_consent`         | Selection | `express`, `written` |
| `voiceml_ai_consent_source`  | Char      |                      |
| `voiceml_ai_consent_date`    | Datetime  |                      |
| `voiceml_ai_consent_scope`   | Char      |                      |
| `voiceml_ai_consent_revoked` | Datetime  |                      |

Public methods: `action_voiceml_agent_call()` opens the agent list for the contact;
`voiceml_agent_call(agent)` places the call and returns the call record.

### `crm.lead` (with `voiceml_crm`)

Both are computed, not stored, and visible to VoiceML users only. They count and read
only the calls the current user may read.

| Field                             | Type    | Notes                                                                                                |
| --------------------------------- | ------- | ---------------------------------------------------------------------------------------------------- |
| `voiceml_call_count`              | Integer | Number of calls linked to the lead                                                                   |
| `voiceml_latest_recorded_summary` | Text    | Latest Recorded Call Summary: the summary of the lead's most recent call whose analysis is completed |

Public methods: `action_voiceml_calls()` opens the lead's calls;
`action_voiceml_callback()` is **Call via Callback**.

### `sms.sms`, `sms.tracker`, `sms.composer`, `mail.notification`

| Model               | Field                | Notes                                                                                                                 |
| ------------------- | -------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `sms.sms`           | `voiceml_number_id`  | The sender chosen for this message                                                                                    |
| `sms.tracker`       | `voiceml_sid`        | The provider's Message SID                                                                                            |
| `sms.tracker`       | `voiceml_company_id` | The company that sent the message                                                                                     |
| `sms.tracker`       | `voiceml_checked`    | When the provider was last asked for this message's status                                                            |
| `sms.composer`      | `voiceml_number_id`  | **Send From**: one of the company's numbers that is not ignored                                                       |
| `sms.composer`      | `voiceml_sms`        | Computed: the current company sends through VoiceML. Hides **Send From** otherwise.                                   |
| `mail.notification` | `sms_number`         | A standard field; the module adds an index, because inbound SMS looks the last conversation up by the sender's number |

## Data records

| XML id                                           | What                                                      |
| ------------------------------------------------ | --------------------------------------------------------- |
| `voiceml_connector.group_voiceml_user`           | VoiceML / User                                            |
| `voiceml_connector.group_voiceml_admin`          | VoiceML / Administrator                                   |
| `voiceml_connector.group_voiceml_webhook`        | Technical group for webhooks                              |
| `voiceml_connector.group_voiceml_relay`          | Technical group for the relay                             |
| `voiceml_connector.user_voiceml_webhook`         | `__voiceml_webhook__`, inactive                           |
| `voiceml_connector.user_voiceml_relay`           | `__voiceml_relay__`, active, no password                  |
| `voiceml_connector.cron_fetch_audio`             | Download recordings and voicemail (hourly)                |
| `voiceml_connector.cron_fetch_prices`            | Read call prices (every 5 minutes)                        |
| `voiceml_connector.cron_reconcile_browser_calls` | Confirm browser calls (every 2 minutes)                   |
| `voiceml_connector.cron_reconcile_sms_receipts`  | Ask for missing SMS delivery receipts (every 10 minutes)  |
| `voiceml_connector.cron_analyze_recordings`      | Transcribe and summarize recorded calls (every 5 minutes) |
| `voiceml_connector.tool_*`                       | The nine agent tools                                      |

What each job does is in [Architecture](architecture.md#scheduled-jobs).

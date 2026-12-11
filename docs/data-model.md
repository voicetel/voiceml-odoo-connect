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
    voiceml_number }o--o| res_users : "rings"
    voiceml_number }o--o| voiceml_app : "runs"
    voiceml_number }o--o| voiceml_agent : "connects"
    voiceml_agent }o--o{ voiceml_agent_tool : "enables"
    voiceml_agent }o--o{ res_users : "hands off to"
    voiceml_call }o--o| res_partner : "contact"
    voiceml_call }o--o| res_users : "user"
    voiceml_call }o--o| voiceml_agent : "agent"
    res_users }o--o| voiceml_caller_id : "presents"
```

## `voiceml.number`: phone numbers

Created and removed by Sync. Record name: the number.

| Field             | Type                   | Notes                                       |
| ----------------- | ---------------------- | ------------------------------------------- |
| `phone`           | Char, required         | E.164. Read-only.                           |
| `sid`             | Char, required, unique | `PN…`. Read-only.                           |
| `friendly_name`   | Char                   | From the provider. Read-only.               |
| `company_id`      | Many2one res.company   | Required                                    |
| `ignored`         | Boolean                | Leave this number's configuration alone     |
| `user_id`         | Many2one res.users     | Ring User. Internal users only.             |
| `app_id`          | Many2one voiceml.app   | Same company                                |
| `agent_id`        | Many2one voiceml.agent | Same company                                |
| `record_calls`    | Boolean                | Record calls routed to a user               |
| `call_record`     | Boolean                | Create a target record for each call        |
| `ring_user_ids`   | Many2many res.users    | Ring group members                          |
| `ring_timeout`    | Integer                | Seconds the group rings                     |
| `ring_greeting`   | Text                   | Group voicemail greeting                    |
| `menu_id`         | Many2one voiceml.menu  | Routes the number to a spoken menu          |
| `target_model_id` | Many2one ir.model      | Inbound SMS target; a model with a chatter  |
| `target_defaults` | Text                   | Python dictionary literal of default values |

Constraints: valid phone and SID; at most one of `user_id`, `app_id`, `agent_id`.

## `voiceml.sip.domain`, `.credential.list`, `.credential`: extensions

SIP domains (`SD…`), credential lists (`CL…`) and credentials (`CR…`) are synced from
VoiceML. A credential is a user's extension: username plus a write-only password, mapped
to a user and a domain.

| Model           | Field                                                                       | Notes                                          |
| --------------- | --------------------------------------------------------------------------- | ---------------------------------------------- |
| domain          | `sid`, `domain_name`, `friendly_name`, `company_id`                         | The registration domain                        |
| credential.list | `sid`, `friendly_name`, `company_id`                                        | Groups credentials                             |
| credential      | `sid`, `username`, `password`, `credential_list_id`, `domain_id`, `user_id` | One extension per user; password is write-only |

`res.users.voiceml_webphone()` returns the current user's own registration values
(username, password, domain) and nothing else. A domain's **Route Calls** action pushes
its voice URL (`/voiceml/webhook/sip`) so SIP calls to its extensions reach Odoo.

## `voiceml.menu` and `voiceml.menu.option`: spoken menus

A menu is a spoken call flow: a welcome message and a list of digit options. Each option
has exactly one destination — a user, a number, another menu, or hang-up.

| Field                                      | Type                             | Notes                                        |
| ------------------------------------------ | -------------------------------- | -------------------------------------------- |
| `name`, `welcome`, `invalid`, `timeout`    | Char/Text/Integer                | Greeting, invalid message, gather timeout    |
| `option_ids`                               | One2many voiceml.menu.option     | The digit choices                            |
| `digit`, `label`                           | Char                             | One of `0-9`, `*`, `#`, and its spoken label |
| `user_id`, `phone`, `submenu_id`, `action` | Many2one/Char/Many2one/Selection | One destination per option                   |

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
has started.

## `voiceml.call`: the call log

Record name: the Call SID. Newest first. Every field is read-only; calls are written by
webhooks, by click-to-call and by the relay.

| Field               | Type                   | Notes                                                                                                   |
| ------------------- | ---------------------- | ------------------------------------------------------------------------------------------------------- |
| `sid`               | Char, required, unique | `CA…`                                                                                                   |
| `parent_sid`        | Char                   | Reserved for the parent call's SID                                                                      |
| `company_id`        | Many2one res.company   | Required                                                                                                |
| `direction`         | Selection              | `inbound`, `outbound`                                                                                   |
| `from_number`       | Char                   | E.164, or empty when the provider sent something else                                                   |
| `to_number`         | Char                   | Same                                                                                                    |
| `partner_id`        | Many2one res.partner   | Matched on the other party's number                                                                     |
| `user_id`           | Many2one res.users     | The user rung, or who placed the call                                                                   |
| `status`            | Selection              | `queued`, `initiated`, `ringing`, `in-progress`, `completed`, `busy`, `failed`, `no-answer`, `canceled` |
| `date_end`          | Datetime               | When the final status arrived                                                                           |
| `duration`          | Integer                | Seconds                                                                                                 |
| `price`             | Float (12, 5)          | Stored as a positive amount                                                                             |
| `price_unit`        | Char                   | Currency code                                                                                           |
| `price_done`        | Boolean                | The price has been read                                                                                 |
| `recording_sid`     | Char                   | `RE…`                                                                                                   |
| `recording_id`      | Many2one ir.attachment | The downloaded recording                                                                                |
| `voicemail_sid`     | Char                   | `RE…`                                                                                                   |
| `voicemail_id`      | Many2one ir.attachment | The downloaded voicemail                                                                                |
| `audio_skipped`     | Boolean                | A download failed or was too large                                                                      |
| `audio_tries`       | Integer                | Failed download attempts                                                                                |
| `agent_id`          | Many2one voiceml.agent | Set on agent calls                                                                                      |
| `handoff_target_id` | Many2one res.users     | Who the agent transferred to                                                                            |
| `agent_outcome`     | Selection              | `completed`, `hangup`, `transfer`, `machine`, `max_duration`, `max_turns`, `idle`, `error`              |
| `transcript`        | Text                   | From the relay                                                                                          |
| `record_model_id`   | Many2one ir.model      | The linked record's model                                                                               |
| `record_res_id`     | Integer                | The linked record's id                                                                                  |
| `summary`           | Text                   | From the relay                                                                                          |

Public methods:

| Method                                   | Use                                                                            |
| ---------------------------------------- | ------------------------------------------------------------------------------ |
| `action_click_to_call(number)`           | Place a click-to-call for the current user                                     |
| `action_listen()`                        | Open the live audio URL for a call whose download was skipped                  |
| `voiceml_relay_verify/start/tool/finish` | The relay's methods; see [Webhook reference](webhooks.md#relay-facing-methods) |

## `voiceml.agent`: AI voice agents

Archivable.

| Field                    | Type                         | Notes                                           |
| ------------------------ | ---------------------------- | ----------------------------------------------- |
| `name`                   | Char, required               |                                                 |
| `active`                 | Boolean                      |                                                 |
| `company_id`             | Many2one res.company         | Required                                        |
| `language`               | Char, required               | BCP-47. Default `en-US`.                        |
| `voice`                  | Char                         | Up to 100 characters                            |
| `welcome_greeting`       | Text, required               | Up to 500 characters; must disclose an AI       |
| `system_prompt`          | Text, required               | Up to 20,000 characters                         |
| `tool_ids`               | Many2many voiceml.agent.tool | Enabled tools                                   |
| `handoff_user_ids`       | Many2many res.users          | Handoff targets                                 |
| `max_duration`           | Integer                      | Seconds, 10–14,400. Default 600.                |
| `max_turns`              | Integer                      | 1–100. Default 30.                              |
| `record_call`            | Boolean                      |                                                 |
| `target_model_id`        | Many2one ir.model            | Record target for `create_record`               |
| `target_defaults`        | Text                         | Default values for created records              |
| `call_start`, `call_end` | Float                        | Calling window hours, 0–24. Default 9 and 17.   |
| `call_timezone`          | Selection                    | Default `UTC`                                   |
| `interruptible`          | Selection                    | `any`, `speech`, `dtmf`, `none`. Default `any`. |
| `speech_timeout`         | Integer                      | Milliseconds; 0 or 600–5,000                    |
| `tts_provider`           | Selection                    | `Google`, `Amazon`, `ElevenLabs`                |
| `transcription_provider` | Selection                    | `Google`, `Deepgram`                            |
| `per_call_provider`      | Boolean, computed            | The profile sets speech providers per call      |
| `extended_relay`         | Boolean, computed            | The profile honours every relay attribute       |

## `voiceml.agent.tool`: the tool list

Seeded with nine records; `key` is unique.

| Field         | Type           |
| ------------- | -------------- |
| `key`         | Char, required |
| `name`        | Char, required |
| `description` | Text           |

## `voiceml.target.mixin`

An abstract model shared by numbers and agents: `target_model_id`, `target_defaults`,
and the validation of the defaults (a dictionary literal of stored, non-computed scalar
fields of the target model).

## Fields added to standard models

### `res.company`

| Field                   | Type                             | Notes                                     |
| ----------------------- | -------------------------------- | ----------------------------------------- |
| `voiceml_provider`      | Selection, required              | `voiceml` or `twilio`. Default `voiceml`. |
| `voiceml_api_host`      | Char, computed, stored, editable | From the profile                          |
| `voiceml_account_sid`   | Char, unique                     |                                           |
| `voiceml_api_key`       | Char                             | System administrators only                |
| `voiceml_relay_url`     | Char                             | `wss://`                                  |
| `voiceml_llm_url`       | Char                             | `https://`                                |
| `voiceml_llm_model`     | Char                             |                                           |
| `voiceml_llm_key`       | Char                             | System administrators only                |
| `voiceml_fetch_prices`  | Boolean                          |                                           |
| `voiceml_balance`       | Char                             | Read-only                                 |
| `voiceml_sms`           | Boolean                          | Send SMS via VoiceML                      |
| `voiceml_sms_number_id` | Many2one voiceml.number          | Default SMS Number                        |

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

### `sms.sms`, `sms.tracker`, `sms.composer`

| Model          | Field                | Notes                              |
| -------------- | -------------------- | ---------------------------------- |
| `sms.sms`      | `voiceml_number_id`  | The sender chosen for this message |
| `sms.tracker`  | `voiceml_sid`        | The provider's Message SID         |
| `sms.tracker`  | `voiceml_company_id` | The company that sent the message  |
| `sms.composer` | `voiceml_number_id`  | **Send From**                      |

## Data records

| XML id                                    | What                                     |
| ----------------------------------------- | ---------------------------------------- |
| `voiceml_connector.group_voiceml_user`    | VoiceML / User                           |
| `voiceml_connector.group_voiceml_admin`   | VoiceML / Administrator                  |
| `voiceml_connector.group_voiceml_webhook` | Technical group for webhooks             |
| `voiceml_connector.group_voiceml_relay`   | Technical group for the relay            |
| `voiceml_connector.user_voiceml_webhook`  | `__voiceml_webhook__`, inactive          |
| `voiceml_connector.user_voiceml_relay`    | `__voiceml_relay__`, active, no password |
| `voiceml_connector.cron_fetch_audio`      | Download recordings and voicemail        |
| `voiceml_connector.cron_fetch_prices`     | Read call prices                         |
| `voiceml_connector.tool_*`                | The nine agent tools                     |

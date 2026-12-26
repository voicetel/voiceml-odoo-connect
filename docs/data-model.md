# Data model

For the developer and the integrator. Before: [Architecture](architecture.md). Next:
[Webhook reference](webhooks.md) and [Development](development.md).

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
    res_company ||--o{ voiceml_phone_call : owns
    voiceml_number }o--o| res_users : "rings"
    voiceml_number }o--o{ res_users : "rings as a group"
    voiceml_number }o--o| voiceml_app : "runs"
    voiceml_number }o--o| voiceml_agent : "connects"
    voiceml_number }o--o| voiceml_menu : "plays"
    voiceml_menu ||--o{ voiceml_menu_option : "offers"
    voiceml_phone_call }o--|| res_users : "placed or taken by"
    voiceml_phone_call }o--o| voiceml_phone_conference : "joins"
    voiceml_phone_call }o--o| voiceml_queue_call : "picks up"
    voiceml_queue ||--o{ voiceml_queue_call : "waiting callers"
    voiceml_phone_conference ||--o{ voiceml_phone_conference_participant : "participants"
    voiceml_agent }o--o{ voiceml_agent_tool : "enables"
    voiceml_agent }o--o{ res_users : "hands off to"
    voiceml_call }o--o| res_partner : "contact"
    voiceml_call }o--o| res_users : "user"
    voiceml_call }o--o| voiceml_agent : "agent"
    voiceml_call }o--o{ res_users : "ring group members"
    voiceml_call ||--o{ voiceml_call_recording : "browser recordings"
    voiceml_sms_read }o--|| res_users : "read by"
    res_users }o--o| voiceml_caller_id : "presents"
```

## `voiceml.number`: phone numbers

Created and removed by Sync. Record name: the number.

| Field                         | Type                     | Notes                                                                                                     |
| ----------------------------- | ------------------------ | --------------------------------------------------------------------------------------------------------- |
| `phone`                       | Char, required           | E.164. Read-only.                                                                                         |
| `sid`                         | Char, required, unique   | `PN…`, unique per company. Read-only.                                                                     |
| `friendly_name`               | Char                     | From the provider. Read-only.                                                                             |
| `voiceml_sms_capable`         | Boolean                  | Provider says this number can send SMS; set on sync or first MMS send. Read-only                          |
| `voiceml_mms_capable`         | Boolean                  | Provider says this number can send picture messages (MMS); gates outbound MMS. Read-only                  |
| `voiceml_capabilities_synced` | Boolean                  | Whether provider capabilities were fetched; false triggers a lazy fetch on the first MMS send             |
| `company_id`                  | Many2one res.company     | Required                                                                                                  |
| `ignored`                     | Boolean                  | Leave this number's configuration alone                                                                   |
| `user_id`                     | Many2one res.users       | Ring User. Internal users of the number's company only.                                                   |
| `app_id`                      | Many2one voiceml.app     | Same company                                                                                              |
| `agent_id`                    | Many2one voiceml.agent   | Same company                                                                                              |
| `menu_id`                     | Many2one voiceml.menu    | Same company. Routes the number to a spoken menu.                                                         |
| `queue_id`                    | Many2one voiceml.queue   | Same company. Routes the number to an inbound queue with agent pickup.                                    |
| `ring_user_ids`               | Many2many res.users      | Ring group members; at most 10, all of the number's company                                               |
| `ring_timeout`                | Integer                  | Rings For: seconds the group rings. 5 to 600, default 20.                                                 |
| `ring_greeting`               | Text                     | Group voicemail greeting. Default "No one is available right now. Please leave a message after the tone." |
| `record_calls`                | Boolean                  | Record User Calls: record calls routed to a user                                                          |
| `call_record`                 | Boolean                  | Create a Record From Calls: create a target record for each call                                          |
| `business_hours`              | Boolean                  | Answer Within Hours: answer calls to the user only inside the schedule                                    |
| `business_hours_tz`           | Selection, required      | Timezone of the schedule. Default: the company's timezone, UTC when it has none.                          |
| `open_mon` … `open_sun`       | Float                    | Opening hour per weekday, 0 to 24. Default 9 on Monday to Friday, 0 on Saturday and Sunday.               |
| `close_mon` … `close_sun`     | Float                    | Closing hour per weekday, 0 to 24. Default 17 on Monday to Friday, 0 on Saturday and Sunday.              |
| `holiday_ids`                 | One2many voiceml.holiday | Dates on which the weekday's hours do not apply, while `business_hours` is on                             |
| `closed_action`               | Selection, required      | When Closed: `message` (default) or `voicemail`                                                           |
| `closed_message`              | Text                     | Message When Closed. Default "We are closed right now. Please call back during business hours."           |
| `target_model_id`             | Many2one ir.model        | Target of inbound SMS and of records from calls; a model with a chatter                                   |
| `target_defaults`             | Text                     | Python dictionary literal of default values                                                               |

The weekday suffixes are `mon`, `tue`, `wed`, `thu`, `fri`, `sat`, `sun`. Equal opening
and closing hours mean closed that day; a closing hour below the opening hour means the
day runs past midnight. A holiday replaces the weekday's hours for its date.

Constraints: valid phone and SID; at most one of `user_id`, `app_id`, `agent_id`,
`menu_id`, `queue_id` and a non-empty `ring_user_ids`; the agent, the user and every
ring-group member belong to the number's company; a ring group has at most 10 members.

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
| `code`            | Text                 | Python snippet; written by system administrators only               |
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
webhooks, by click-to-call, by the analysis job and by the relay.

| Field                          | Type                   | Notes                                                                                                                                             |
| ------------------------------ | ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `sid`                          | Char, required, unique | `CA…`                                                                                                                                             |
| `parent_sid`                   | Char                   | The parent call's SID; on a call placed from the browser phone, the browser's own leg                                                             |
| `company_id`                   | Many2one res.company   | Required                                                                                                                                          |
| `direction`                    | Selection              | `inbound`, `outbound`, `internal` (a browser phone user's call to a colleague, logged under the caller's browser leg, without numbers or contact) |
| `from_number`                  | Char                   | E.164, or empty when the provider sent something else                                                                                             |
| `to_number`                    | Char                   | Same                                                                                                                                              |
| `partner_id`                   | Many2one res.partner   | Matched on the other party's number; on an outbound agent call, the contact the call was placed for                                               |
| `user_id`                      | Many2one res.users     | The user rung, the user reached through a menu, or who placed the call                                                                            |
| `peer_user_id`                 | Many2one res.users     | Colleague: on an internal call, the colleague the user called. They may read the call, and its voicemail is theirs                                |
| `ring_user_ids`                | Many2many res.users    | The ring-group members this call rang; each of them may read the call                                                                             |
| `status`                       | Selection              | `queued`, `initiated`, `ringing`, `in-progress`, `completed`, `busy`, `failed`, `no-answer`, `canceled`                                           |
| `date_end`                     | Datetime               | When the final status arrived                                                                                                                     |
| `duration`                     | Integer                | Seconds                                                                                                                                           |
| `price`                        | Float (12, 5)          | Stored as a positive amount                                                                                                                       |
| `price_unit`                   | Char                   | Currency code                                                                                                                                     |
| `price_done`                   | Boolean                | The price has been read, or given up                                                                                                              |
| `price_tries`                  | Integer                | Polls that found no price yet; given up at 12                                                                                                     |
| `status_checked_at`            | Datetime               | Status Read: when the job last read the call's status from the provider                                                                           |
| `recording_sid`                | Char                   | `RE…`                                                                                                                                             |
| `recording_id`                 | Many2one ir.attachment | The downloaded recording                                                                                                                          |
| `recording_requested`          | Boolean                | The provider was asked to record this agent call                                                                                                  |
| `audio_skipped`                | Boolean                | Recording Skipped: its download failed or it was too large                                                                                        |
| `audio_tries`                  | Integer                | Recording Tries: failed downloads of the recording; given up at 5                                                                                 |
| `voicemail_sid`                | Char                   | `RE…`                                                                                                                                             |
| `voicemail_id`                 | Many2one ir.attachment | The downloaded voicemail                                                                                                                          |
| `voicemail_skipped`            | Boolean                | The voicemail's download failed or it was too large                                                                                               |
| `voicemail_tries`              | Integer                | Failed downloads of the voicemail; given up at 5                                                                                                  |
| `voicemail_transcript`         | Text                   | The provider's transcription of the voicemail                                                                                                     |
| `transfer_recording_sid`       | Char                   | `RE…`: the part recorded after a browser phone user transferred the call                                                                          |
| `transfer_recording_id`        | Many2one ir.attachment | Recording After Transfer: the downloaded part after the transfer                                                                                  |
| `transfer_recording_skipped`   | Boolean                | Its download failed or it was too large                                                                                                           |
| `transfer_recording_tries`     | Integer                | Failed downloads of it; given up at 5                                                                                                             |
| `conference_recording_sid`     | Char                   | `RE…`: the recording of a browser phone conference room, on the host call                                                                         |
| `conference_recording_id`      | Many2one ir.attachment | Conference Recording: the downloaded room recording                                                                                               |
| `conference_recording_skipped` | Boolean                | Its download failed or it was too large                                                                                                           |
| `conference_recording_tries`   | Integer                | Failed downloads of it; given up at 5                                                                                                             |
| `recording_ids`                | One2many               | Browser Recordings: the `voiceml.call.recording` rows the browser phone made on this call                                                         |
| `agent_id`                     | Many2one voiceml.agent | Set on agent calls                                                                                                                                |
| `handoff_target_id`            | Many2one res.users     | Transferred To: the user an agent or a browser phone user transferred the call to. They may read the call, and its voicemail notice goes to them  |
| `transferred_by_id`            | Many2one res.users     | Transferred By: the browser phone user who transferred the call                                                                                   |
| `transfer_number`              | Char                   | Transferred To Number: the number a browser phone user transferred the call to                                                                    |
| `missed`                       | Boolean                | Missed: nobody took the call where it rang. Set by the `<Dial>` action of a call to a user or a ring group on no answer, busy or failed           |
| `agent_outcome`                | Selection              | `completed`, `hangup`, `transfer`, `machine`, `max_duration`, `max_turns`, `idle`, `disconnected` (not final), `error`                            |
| `relay_binding`                | Char                   | The secret in this agent call's relay URL (`?t=`). System administrators only                                                                     |
| `relay_finished_at`            | Datetime               | When the relay last delivered a session's result                                                                                                  |
| `relay_session`                | Char                   | The id of the current relay socket that holds the agent call, or held it last. System administrators only                                         |
| `relay_provider_session`       | Char                   | The provider's stable ConversationRelay `sessionId`, shared by reconnecting sockets. System administrators only                                   |
| `relay_state`                  | Text                   | Checkpoint of the logical session's history, transcript, summary, turns and deadline. System administrators only                                  |
| `relay_lease_until`            | Datetime               | Until when that socket holds the call; empty once it has finished. System administrators only                                                     |
| `transcript`                   | Text                   | From the relay on an agent call; from the analysis job on a recorded call                                                                         |
| `summary`                      | Text                   | Same                                                                                                                                              |
| `analysis_state`               | Selection              | Recorded-call analysis: empty (not attempted), `pending`, `completed`, `failed`, `skipped`                                                        |
| `analysis_attempts`            | Integer                | Failed analysis attempts; `failed` at 4                                                                                                           |
| `analysis_retry_at`            | Datetime               | Earliest time of the next attempt                                                                                                                 |
| `record_model_id`              | Many2one ir.model      | The linked record's model                                                                                                                         |
| `record_res_id`                | Integer                | The linked record's id                                                                                                                            |

The three `analysis_*` fields and the job that fills them come from the abstract model
`voiceml.recording.analysis.mixin`, which `voiceml.call` inherits. It holds the part of
the call log that talks to the model API, and `voiceml.call` is its only user.

Public methods:

| Method                                                                                       | Use                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `action_click_to_call(number, lead_id=False)`                                                | Place a click-to-call by callback for the current user. With `voiceml_crm`, `lead_id` names the lead the call is placed from, which becomes the call's record when the number is the lead's                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `action_browser_call(number, lead_id=False, user_id=False, video=False, extension_id=False)` | Authorises one call from the browser phone: formats the number, checks the caller ID and the record the call was placed from, and returns `{ticket, to}`, or `False` when the company's browser phone is not set up. With `user_id`, a call to that colleague instead: refuses one who cannot take a call (Do Not Disturb included) and returns `{ticket, to, colleague_id, video}`, `to` the colleague's name. With `extension_id`, an audio-only call to that extension returns `{ticket, to, extension_id}`; its SIP address stays on the server. A `video` call is for a colleague only, and is refused unless the company's **Video Calls Between Colleagues** applies and the colleague's browser phone rings |
| `action_browser_hold(call_sid)`                                                              | Puts the other party of the user's browser leg `call_sid` in the user's hold queue; returns `{id, remote}`. Used by the panel when the call's SDK has no `call.hold()` (Twilio)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `action_browser_messages(call_sid)`                                                          | Lets the user's live browser leg `call_sid` exchange messages with the colleague's browser on the call; returns `True`. Refused on a call that is not between two colleagues' browsers, or in a conference                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `action_browser_resume(session_id)`                                                          | Returns `{ticket}`, a ticket with which the browser brings the user's call on hold back                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `action_browser_transfer(number, call_sid=False, session_id=False, user_id=False)`           | Blind transfer of the other party, on the live browser leg `call_sid` or the call on hold `session_id`, to the colleague `user_id` or else to `number`. Refuses a colleague who cannot take a call. Records who transferred the call and to whom                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `action_browser_join(call_sid, other_sid=False, session_id=False)`                           | Attended transfer: joins the other party of the call on hold, the other line's browser leg `other_sid` or the hold queue's `session_id`, to the other party of the live browser leg `call_sid`, in a conference of two, and records who transferred the call and to whom. Returns `True`, or `False` when the caller could not follow and stays on hold. Refuses the same call twice                                                                                                                                                                                                                                                                                                                                |
| `action_browser_conference(call_sid)`                                                        | Starts a controlled room for the user's live call, moves its other party into it, and returns `{ticket, remote, conference}` for the host's rejoin                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `action_browser_conference_state(conference_id)`                                             | Returns the host's authorised room snapshot, reconciled with the provider's live participants; a finished room returns its done state                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `action_browser_conference_invite(conference_id, number=False, user_id=False)`               | Invites a PSTN number or colleague. Phone destinations use Create Participant; a browser-capable colleague receives an expiring single-use invitation                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `action_browser_conference_remove(conference_id, participant_id)`                            | Removes a non-host participant and returns the live snapshot; the host cannot be removed this way                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `action_browser_conference_leave(conference_id)`                                             | Ends the host's room for everyone, including legs which have not joined                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `action_browser_conference_accept(conference_id)`                                            | Returns the invited user's `{ticket, remote, conference}`; refuses an expired, used or other user's invitation                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `action_browser_conference_decline(conference_id)`                                           | Declines the invited user's pending invitation and releases its place                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `action_browser_queue_pick_up(entry_id)`                                                     | Claims the entry and returns `{remote, queue_id, entry_id, state}`; the separate dequeue RPC rings the selected agent. Locks the entry and the first agent wins                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `action_browser_queue_dequeue(entry_id)`                                                     | Performs the provider dequeue after the pickup claim has committed, without holding the entry row lock across HTTP. A 404 retry is accepted only when the stored agent document proves an earlier dequeue; an unexplained member 404 remains retryable and preserves any fallback                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `action_browser_park(call_sid, slot)`                                                        | Parks the other party of the user's live browser leg `call_sid` in the company's parking slot `slot` (1 to the company's **Parking Slots**), and returns `{slot, remote}`. Refuses a slot that is not the company's or that holds a call                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `action_browser_pick_up(slot)`                                                               | Returns `{ticket, remote}`, a ticket with which the browser brings the call parked in `slot` to the current user, who handles it from then on. Refuses an empty slot, a call whose three minutes are over, and one another user's ticket may still bring                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `action_browser_hangup_held(session_id)`                                                     | Ends the user's call on hold                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `action_browser_recording(call_sid)`                                                         | Returns `{policy, recording, automatic, can_record}` for the user's live browser leg `call_sid`. Under **Always**, on a call answered in the browser and not yet recorded, it starts the company's recording first                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `action_browser_record(call_sid, start=True)`                                                | Starts a recording of the user's browser leg `call_sid`, or stops the user's own; returns the same state. Refused under **Off**, and for a stop of a call the company records                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `action_listen()`                                                                            | Open the live audio URL of the first audio that was not downloaded: the recording, the voicemail, the recording after a transfer, then the conference recording                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `action_create_record()`                                                                     | Create a record of the number's target model and link it; on a linked call, open the linked record                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `action_open_record()`                                                                       | Open the linked record, after checking the user may read it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `voiceml_relay_verify/start/state/tool/finish`                                               | The relay's methods; see [Webhook reference](webhooks.md#relay-facing-methods)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |

`voiceml_crm` adds no fields to `voiceml.call`. It adds the method
`action_voiceml_create_lead()` (**Create CRM Lead**), links an ending call to its
matching lead, and logs the call's one-line note on the linked lead.

## `voiceml.phone.call`: browser phone calls

"Browser Phone Call": one row per call of the browser phone, from the ticket that
authorises it to the end of the call. `voiceml.call.action_browser_call` writes the row
of an outbound call; the first hold in the hold queue or transfer of an inbound call
writes its row, and so does a park. The **On Hold** state and the hold fields are used
by the hold queue (Twilio); a call held in the call by the VoiceML RTC SDK changes
nothing here, since Odoo's server is not involved. The **Parked** state and the parking
fields are used by [call parking](browser-phone.md#call-parking), on both providers; a
unique index keeps one parked call per company and slot. The ticket is all the browser
receives. Only system administrators have access to the model, within their companies.
See [Browser phone](browser-phone.md).

| Field               | Type                              | Notes                                                                                                                    |
| ------------------- | --------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `company_id`        | Many2one res.company              | Required                                                                                                                 |
| `user_id`           | Many2one res.users                | Required. Who placed or took the call, or picked it up from a parking slot                                               |
| `direction`         | Selection, required               | `outbound`, `inbound`, `internal` (a call to a colleague or extension)                                                   |
| `state`             | Selection, required               | `ticket` (Ticket Issued), `active`, `held` (On Hold), `parked` (Parked), `conference` (In Conference), `done` (Finished) |
| `ticket`            | Char, unique                      | 32 random characters; single use, cleared when used. A resume ticket replaces it on hold, a pick-up ticket while parked. |
| `ticket_date`       | Datetime                          | A ticket is refused two minutes after this                                                                               |
| `colleague_id`      | Many2one res.users                | Colleague: on an internal call, the colleague it rings                                                                   |
| `extension_id`      | Many2one voiceml.sip.credential   | Direct extension call: the credential whose server-side SIP URI is used                                                  |
| `destination`       | Char                              | The number dialled, E.164; empty on an internal call                                                                     |
| `caller_id`         | Char                              | The caller ID the destination sees                                                                                       |
| `remote`            | Char                              | Other Party: the number, colleague name or extension label shown in the panel                                            |
| `record_model_id`   | Many2one ir.model                 | The type of the record the call was placed from (a CRM lead)                                                             |
| `record_res_id`     | Integer                           | That record                                                                                                              |
| `parent_sid`        | Char, unique                      | First Browser Leg of an outbound call: the dialled leg reports with it as its parent                                     |
| `browser_sid`       | Char, unique                      | Browser Leg: the current one, a new one after a resume                                                                   |
| `other_sid`         | Char                              | Other Party's Leg: the leg hold, transfer and parking move                                                               |
| `held_since`        | Datetime                          | When the call was put on hold or parked; the hold ends after 15 minutes, the parking after three                         |
| `logged`            | Boolean                           | The call log entry of the dialled leg has its final status                                                               |
| `transfer_user_id`  | Many2one res.users                | Transferred To: the colleague the user transferred the call to                                                           |
| `transfer_number`   | Char                              | Transferred To Number: the number the user transferred the call to                                                       |
| `park_slot`         | Integer                           | The parking slot the call is or was parked in                                                                            |
| `parked_by_id`      | Many2one res.users                | The user who parked the call, whom it rings when nobody picks it up                                                      |
| `conference_id`     | Many2one voiceml.phone.conference | The room the host rejoins, or the room a browser invitation joins                                                        |
| `conference_invite` | Boolean                           | Whether this row is a colleague's pending browser invitation rather than the host's call                                 |
| `queue_entry_id`    | Many2one voiceml.queue.call       | The inbound queue entry this agent picked up                                                                             |
| `messages_sid`      | Char                              | The browser leg whose messages the provider reports to Odoo, on a call between two colleagues                            |
| `is_check`          | Boolean                           | Call Check: a test call that plays Odoo's own message and rings nobody                                                   |
| `video`             | Boolean                           | Video Call: the two browsers exchange the media directly                                                                 |

Tickets that were never used and the rows of finished calls are deleted a day after they
were made, when a new ticket is issued. A call in progress keeps its row; a row still in
a live state after two days was left by a final event that never arrived, and is deleted
too.

## `voiceml.queue`: inbound queues

"VoiceML Inbound Queue": a company queue with `name`, `token` for its provider-friendly
name, provider `sid`, `active`, `agent_ids`, `max_size` (1 to 5000), `wait_timeout`
seconds (5 to 600), and optional `fallback_user_id`. `entry_ids` are its waiting and
finished callers. The provider queue is found or created on first use; capacity edits
converge on the next enqueue. See [Inbound queues](browser-phone.md#inbound-queues).

## `voiceml.queue.call`: queued callers

One inbound caller leg: `queue_id`, `company_id`, `call_id` (the call log), `number_id`
(the called number, retained for fallback scheduling), `call_sid`, `remote`, `state`
(`waiting`, `ringing`, `active`, `done`, `abandoned`, `timeout`, `full`), `end_reason`,
`enqueued_at`, `agent_id`, and `agent_call_id` (the answered agent's browser-call row).
`claimed_at` is when an agent's pickup claimed the entry; `answered_at` and
`agent_duration` record the answered call and its agent talk time. `enqueue_document`,
`agent_document` and `fallback_document` store the exact TwiML for idempotent provider
retries. The provider leg is unique. Pickup claims the entry and marks it `ringing`; the
separate dequeue RPC fetches the agent document without holding the row lock across
HTTP. The answered webhook and inbound-control check link the agent's browser row and
assign the call log only while the entry is live. Local expiry applies to waiting
callers; the provider Dial action owns ringing results. An active agent row finishing
marks the entry done. Only administrators and the signed webhook user can write these
rows; panel methods use elevation after checking the agent.

## `voiceml.phone.conference`: browser-phone conferences

"Browser Phone Conference": one controlled room, its host and its provider SID. The name
is random and unique per company. `state` is `active` or `done`; `phone_call_ids` are
the host and browser-invited rows, and `participant_ids` the room's legs. Only system
administrators can read or write the model. See
[Conferencing](browser-phone.md#conferencing).

| Field             | Type                                          | Notes                                                |
| ----------------- | --------------------------------------------- | ---------------------------------------------------- |
| `company_id`      | Many2one res.company                          | Required                                             |
| `user_id`         | Many2one res.users                            | Required. The host, who controls the room            |
| `name`            | Char, required, unique                        | Random friendly name, unique per company             |
| `sid`             | Char                                          | Provider conference SID, learned from events or REST |
| `state`           | Selection, required                           | `active`, `done`                                     |
| `phone_call_ids`  | One2many voiceml.phone.call                   | The host's row and the browser-invited rows          |
| `participant_ids` | One2many voiceml.phone.conference.participant | The room's provider legs                             |

## `voiceml.phone.conference.participant`: conference participants

One provider leg in a room, with its Odoo display label and browser-call link.
`call_sid` is the provider leg, `marker` the opaque participant label used to correlate
callbacks, and `label` the name Odoo shows for the participant. `joined` is set only
after the provider confirms the join. `status`, `muted`, `hold` and `is_host` drive the
live snapshot and cleanup. `phone_call_id` links the host or an accepted browser guest;
`user_id` and `number` identify an invited colleague or PSTN participant. Finished
participants leave the live snapshot but remain for audit and cleanup. Only system
administrators can read or write the model.

## `voiceml.call.recording`: browser recordings

"Call Recording": one row per recording the browser phone made, whether a user started
it or the company's **Always** policy did. A call can have several. Every field is
read-only. The row is created when Odoo asks the provider to record, or when the
recording's status callback (`/voiceml/webhook/phone/recording/<id>`) names one Odoo did
not start (a recording made by the `<Dial>` under **Always**). VoiceML users read the
rows of the calls they may read; VoiceML administrators read and manage all of them; the
webhook user creates and updates them. See [Recording](browser-phone.md#recording).

| Field           | Type                        | Notes                                                                   |
| --------------- | --------------------------- | ----------------------------------------------------------------------- |
| `call_id`       | Many2one voiceml.call       | Required; deleted with the call                                         |
| `company_id`    | Many2one res.company        | The call's company, stored                                              |
| `sid`           | Char, required, unique      | `RE…`                                                                   |
| `leg_sid`       | Char                        | Recorded Leg: the user's browser leg                                    |
| `session_id`    | Many2one voiceml.phone.call | The browser-call row that started or received the recording             |
| `user_id`       | Many2one res.users          | Started By; empty for a recording the `<Dial>` made                     |
| `automatic`     | Boolean                     | Started by the company's policy, not by the user                        |
| `status`        | Selection                   | `in-progress` (Recording), `stopped`, `completed`, `absent`, `failed`   |
| `duration`      | Integer                     | Seconds, from the provider's callback                                   |
| `attachment_id` | Many2one ir.attachment      | Audio: `recording-<Call SID>-<Recording SID>.wav`, attached to the call |
| `skipped`       | Boolean                     | Its download failed or it was too large                                 |
| `tries`         | Integer                     | Failed downloads; given up at 5                                         |

The scheduled job "download recordings and voicemail" downloads the completed rows
without audio, after the calls' own audio.

## `voiceml.sms.read`: read marks of conversations

"Read SMS Conversation": how far a user has read a conversation of the browser phone's
[Messages](browser-phone.md#messages) tab, one row per user, company and number (a
unique constraint). Only system administrators have access to the model; the panel's
methods write the current user's own rows, in the current company.

| Field             | Type                 | Notes                                                                           |
| ----------------- | -------------------- | ------------------------------------------------------------------------------- |
| `user_id`         | Many2one res.users   | Required; deleted with the user                                                 |
| `company_id`      | Many2one res.company | Required; deleted with the company                                              |
| `number`          | Char, required       | The conversation's number, E.164                                                |
| `last_message_id` | Integer, required    | The id of the newest text the user has seen; a received text above it is unread |

The mark only moves forward: opening the conversation sets it to its latest text, and so
does a text sent from the panel.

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
| `honours_interruptible`  | Boolean, computed            | The profile honours `interruptible`                        |
| `honours_speech_timeout` | Boolean, computed            | The profile honours `speechTimeout`                        |

## `voiceml.agent.tool`: the tool list

Seeded with nine records; `key` is unique.

| Field         | Type           |
| ------------- | -------------- |
| `key`         | Char, required |
| `name`        | Char, required |
| `description` | Text           |

## `voiceml.sync.mixin`

An abstract model for the records that mirror a resource of the provider's account:
`sid`, `company_id`, unique together. Creating, changing or deleting such a record is
sent to the provider in the same transaction, and a refusal rolls it back.
`_voiceml_load(company, sdk)` makes the company's records those of the provider without
sending anything. A model built on it declares the SID's prefix, the member of a list
page that holds its resources, the SDK's name of each field, and `_voiceml_resource`,
which returns the SDK's resource. `res.company._voiceml_sip_kinds()` lists them in the
order they are loaded.

## `voiceml.sip.domain`: SIP domains

Synced, see above and [SIP](sip.md#domains). `domain_name` is set at creation only.
`recording_mode` and `recording_trim` are read and sent with requests of their own, and
so are the lists it accepts: `register_credential_list_ids`, `call_credential_list_ids`
and `call_ip_list_ids`. `registration_state` says what keeps devices from working.
`has_device_settings` says whether the company's provider has the device settings:
transfers and recording.

## `voiceml.sip.credential.list` and `voiceml.sip.credential`

Synced, see [SIP](sip.md#credential-lists). A credential has a `username`, set at
creation only, and its list. No field holds a password: `action_set_password` and
`_voiceml_create_shown(vals)` make one, send it and hand it to their caller. Creating a
credential by other means works, but nobody learns its password.

A credential of a list in some domain's `register_credential_list_ids` is an extension.
With VoiceTel it is callable when that domain also accepts its list for calls. The
`voiceml_phone_extensions(query)` method returns unassigned extensions for the panel;
`_voiceml_sip_uri(company)` builds the server-side address and never exposes it to the
browser. The domain's `action_push` sets its Voice URL and status callback to the signed
`/voiceml/webhook/sip` and `/voiceml/webhook/call-status` routes. The SIP-origin webhook
finds the arrival domain by the provider's `SipDomainSid` in the company and the caller
by the user part of `From` among that domain's credential lists for calls (one match, or
the call is refused). It accepts the call only from an extension with an assigned user
that `_voiceml_trusted_caller(domain)` accepts: calling into a domain for which the
provider, asked at the time of the call, reports no IP access list for calls and no IP
record (source IP mapping), so that it authenticated the caller by its credentials (both
profiles), and, where the provider profile has SIP devices (VoiceTel), registered. It
logs the resulting outbound call with that user and the destination contact. Odoo's own
fields on the credential are never sent: `user_id`, and `registered`, `device` and
`last_registered` as `action_voiceml_extensions()` of the company last read them.

## `voiceml.sip.ip.list` and `voiceml.sip.ip.address`

Synced, see [SIP](sip.md#ip-access-lists). Addresses entered with a new list are sent
with it; when one is refused, the list is taken back.

## `voiceml.sip.ip.record` and `voiceml.sip.source.mapping`

Synced, see [SIP](sip.md#trunking): an address of the account, and the domain its calls
go to.

## `voiceml.connection.policy`, `voiceml.connection.policy.target`, `voiceml.byoc.trunk`

Synced, see [SIP](sip.md#your-own-carrier-byoc). A domain keeps its trunk as
`byoc_trunk_sid`, which is what is synced; `byoc_trunk_id` is the record of that SID.

## `voiceml.sip.sync`

One line per company and kind of SIP resource: `last_run`, `last_success`, what the
latest load `added`, `changed` and `removed`, and its `error`. Written by loads only.

## The SIP wizards

Transient models, for VoiceML administrators. See [SIP](sip.md).

- `voiceml.sip.credential.wizard` (**New Credential**): `credential_list_id` and
  `username`. Creates the credential and shows its password.
- `voiceml.sip.extension.wizard` (**New Extension**): `domain_id`, a domain of the
  current company that devices register with; `username` (Extension); `user_id`; and
  `credential_list_id`, one of the domain's lists for registration, by default one whose
  devices may also call. Left empty, a list named after the domain is made and accepted
  for registration and for calls. An extension of digits has at most six. Creates the
  credential and shows its password.
- `voiceml.sip.password`: the dialog that shows a password once, with `username`,
  `server` (the domains to register with) and `password`, which has no column.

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

| Field                          | Type                             | Notes                                                                                         |
| ------------------------------ | -------------------------------- | --------------------------------------------------------------------------------------------- |
| `voiceml_provider`             | Selection, required              | `voiceml` or `twilio`. Default `voiceml`. Changed by system administrators only.              |
| `voiceml_api_host`             | Char, computed, stored, editable | From the profile. Changed by system administrators only.                                      |
| `voiceml_account_sid`          | Char, unique                     |                                                                                               |
| `voiceml_api_key`              | Char                             | System administrators only                                                                    |
| `voiceml_relay_url`            | Char                             | `wss://`. Changed by system administrators only.                                              |
| `voiceml_llm_url`              | Char                             | `https://`. Changed by system administrators only.                                            |
| `voiceml_llm_model`            | Char                             |                                                                                               |
| `voiceml_llm_key`              | Char                             | System administrators only                                                                    |
| `voiceml_analyze_calls`        | Boolean                          | Transcribe and Summarize Recorded Calls                                                       |
| `voiceml_speech_model`         | Char                             | Speech-to-Text Model                                                                          |
| `voiceml_fetch_prices`         | Boolean                          |                                                                                               |
| `voiceml_balance`              | Char                             | Read-only                                                                                     |
| `voiceml_spoken_language`      | Selection (installed languages)  | Spoken Language. Empty: the company contact's language                                        |
| `voiceml_transcribe_voicemail` | Boolean                          | Transcribe Voicemail                                                                          |
| `voiceml_sms`                  | Boolean                          | Send SMS via the Voice Provider                                                               |
| `voiceml_sms_number_id`        | Many2one voiceml.number          | Default SMS Number                                                                            |
| `voiceml_sip_sync`             | Selection, required              | Load SIP Configuration: `off`, `hourly` or `daily`. Default `off`                             |
| `voiceml_sip_synced_at`        | Datetime                         | When it was last loaded without a general failure. Read-only                                  |
| `voiceml_phone_enabled`        | Boolean                          | Browser Phone. System administrators only                                                     |
| `voiceml_signing_key_sid`      | Char                             | Signing Key SID, `SK` and 32 hexadecimal digits. System administrators only                   |
| `voiceml_signing_key_secret`   | Char                             | Signing Key Secret, not copied when a company is duplicated. System administrators only       |
| `voiceml_phone_app_sid`        | Char                             | TwiML App SID, `AP` and 32 hexadecimal digits. System administrators only                     |
| `voiceml_browser_recording`    | Selection, required              | Record Browser Calls: `off`, `choice` (User's Choice), `always`. Default `off`                |
| `voiceml_recording_beep`       | Boolean                          | Tone When Recording Starts. Default on; sent only where the profile has `recording_beep`      |
| `voiceml_phone_video`          | Boolean                          | Video Calls Between Colleagues. Default off; offered only where the profile has `video_calls` |
| `voiceml_park_slots`           | Integer                          | Parking Slots: 0 (parking off) to 20. Default 6                                               |

Each has a related field of the same name on `res.config.settings`.

### `res.users`

Readable and writable by the user themselves.

| Field                   | Type                            | Default                                                                                                  |
| ----------------------- | ------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `voiceml_phone`         | Char                            |                                                                                                          |
| `voiceml_extension_ids` | One2many voiceml.sip.credential | The user's SIP extensions. VoiceML administrators only                                                   |
| `voiceml_extension_id`  | Many2one voiceml.sip.credential | The preferred extension to ring. With several extensions, choose one; with one, it is used automatically |
| `voiceml_ring_timeout`  | Integer                         | 20                                                                                                       |
| `voiceml_caller_id_id`  | Many2one voiceml.caller.id      |                                                                                                          |
| `voiceml_greeting`      | Text                            |                                                                                                          |
| `voiceml_screen`        | Boolean                         | True                                                                                                     |
| `voiceml_dnd_until`     | Datetime                        |                                                                                                          |

`voiceml_caller_id_id` accepts only a validated caller ID of one of the user's
companies. `voiceml_extension_id` is limited to the user's own extensions and is checked
against the current company again when a call is routed.

`voiceml_dnd_until` (Do Not Disturb Until) is not copied when a user is duplicated.
While it is in the future nothing rings the user: calls to them go to their voicemail,
and ring groups, transfers, agent handoffs and colleagues' calls pass them by. A time in
the past is not in force.

`voiceml_ring_browser` (Ring Browser Phone) is a company-dependent Boolean that only
VoiceML administrators who may edit users read and write it, not the user. It makes
calls to the user ring their browser phone, alongside their VoiceML Phone when they have
one, on both providers: when the user is called, through a ring group, through an
agent's transfer, and through a colleague's transfer or call from the browser phone. It
defaults to off, and does not ring while Do Not Disturb is in force.

`voiceml_phone_favorites_from` (system administrators only) is set by the upgrade to
19.0.2.0.0: the browser storage keys under which the SIP phone kept the user's
favourites, one a line and one for each extension the user had. The registration passes
them to the browser, which moves those favourites once. An upgrade to a version between
19.0.2.0.0 and 19.0.2.36.x kept one key only. The others are not in the database any
more, but the favourites may still be in the browser: add the missing lines,
`voiceml.phone.favorites:<SIP domain>:<extension>`, and they are moved the next time the
user opens Odoo in it.

Public methods, all for the browser phone and all limited to VoiceML users; the two
activity actions act only on the current user's own call activities:

| Method                                                                                    | Use                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| ----------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `voiceml_phone_registration()`                                                            | What the browser phone needs to register in the current company: `{sdk, token, held, recording, video, park_slots, own_phone, practice, conference_invite, queues}`, `recording` the company's **Record Browser Calls**, `video` whether video calls between colleagues are offered, `park_slots` its **Parking Slots**, `own_phone` whether the user has a **VoiceML Phone** and `practice` `true` (every VoiceML user may use practice mode), and `conference_invite` a pending `{id, host}` or `False`, and `queues` the agent's queue snapshots, with a one-hour access token (and `favorites_from` for a user of the SIP phone, `dnd_until` while the user's Do Not Disturb is in force); `{sdk, practice}` when the company's phone is not set up; `{}` otherwise                                                                                                                                                                       |
| `voiceml_phone_recent(limit=40)`                                                          | The current user's latest calls in the current company for the panel's **Recent** tab, newest first, at most 100: those of the user, transferred or handed to them, internal calls that rang them, or rung through their ring group. Each is `{id, direction, number, name, partner_id, colleague_id, outcome, duration, date}`; an internal call is `outbound` for its user and `inbound` for the colleague, with the other user's `name` and `colleague_id` and no number. `outcome` is one of `answered`, `missed`, `voicemail`, `no_answer`, `busy`, `cancelled`, `failed`, `in_progress`, named from the user's side                                                                                                                                                                                                                                                                                                                     |
| `voiceml_phone_check()`                                                                   | A five-minute token for one test call in the current company, `{token}`, or `False` without a browser phone. The token carries the call's single-use ticket                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `voiceml_phone_held()`                                                                    | The current user's call in the hold queue (Twilio) in the current company, `{id, remote}`, or `False`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `voiceml_phone_queues()`                                                                  | The current agent's active queues in the current company, each `{id, name, max_size, wait_timeout, waiting}`; waiting entries include `{id, remote, name, state, since, wait_time, position, agent_id, agent_name}`, with a contact name only when the user may read it. `[]` for a user without VoiceML access                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `voiceml_phone_parked()`                                                                  | The current company's parking slots, `[{slot, remote}]`, with `remote` `False` for a free slot; an occupied one adds `name` (the contact's, when the user may read it), `since`, `parked_by` and `mine`. Frees a slot whose party was never let go, two minutes after its timeout                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `voiceml_dial_number(number)`                                                             | What the browser phone dials for `number`: the E.164 form of a phone number, formatted from the company's country; `False` for anything else                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `voiceml_phone_colleagues(query="", ids=None)`                                            | The current user's colleagues, by name or the given user `ids`, at most 15, `[{id, name, status, presence}]`: active internal users of the current company with the VoiceML User group, other than the user. `status` is `available` or `busy` (a call in progress in the log, logged within four hours), who can be called or sent a call, or `dnd` or `unreachable` (no VoiceML Phone and no Ring Browser Phone with the company's browser phone set up), who cannot. `presence` is Odoo's `im_status`, a label. `[]` for a user without VoiceML access                                                                                                                                                                                                                                                                                                                                                                                     |
| `voiceml_phone_identify(identity)`                                                        | The colleague behind a browser identity (`client:odoo_…`), `{id, name}`: only an identity of the same database and the current company, of an active internal VoiceML user of the company. `False` otherwise                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `voiceml_phone_dnd(minutes=False)`                                                        | Sets the current user's Do Not Disturb Until to `minutes` from now, 1 to 1440, and returns it; any other value clears it and returns `False`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `voiceml_phone_threads()`                                                                 | The current user's conversations by text in the current company, newest first, at most 30, from the latest 500 texts they may read: `[{number, name, partner_id, last, date, inbound, unread}]`. `name` and `partner_id` name the one readable contact with the number, `last` is the latest text's first 120 characters as plain text, `unread` counts the received texts after the user's read mark. `[]` for a user without VoiceML access                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `voiceml_phone_unread()`                                                                  | The unread texts of all those conversations together, an integer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `voiceml_phone_thread(number)`                                                            | The conversation with `number` (put in E.164 form), `{number, name, partner_id, messages}`, its latest 50 texts oldest first, each `{id, body, date, inbound, author, record, attachments}`; `attachments` lists only files whose attachment and target record the user may read, with `{id, name, mimetype, image, url}`. Marks it read for the user. `False` for a user without VoiceML access                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `voiceml_phone_text(number, body, attachments=None)`                                      | Sends `body` (trimmed, up to 1,600 characters, or empty when attachments are given) as an SMS or MMS to `number`, posted on the record of the conversation's latest text, else the one contact with the number, else a new contact named after it. `attachments` is a list of `{name, mimetype, data}` base64 payloads or attachment ids; up to ten supported files totalling 5 MB become native copies on the message and queued SMS media; marks the conversation read and answers it as `voiceml_phone_thread` does                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `voiceml_phone_card(number)`                                                              | The number card of `number` (put in E.164 form): `{number, partner_id, name, email, shared, history, related}`. `partner_id`, `name` and `email` are the one readable contact with the number, of the current company or of none; `shared` says several have it. `history` is the latest 12 calls (as `voiceml_phone_recent` lines, with `kind` `call`) and texts (`{kind: "text", id, date, direction, text}`, the first 120 characters) with the number that the user may read, newest first. `related` lists, for each installed model among `crm.lead`, `sale.order`, `purchase.order`, `helpdesk.ticket`, `project.task` and `repair.order` the user may read, `{model, label, count, ids, domain, field, can_create}`: the contact's records (`partner_id` `child_of` its commercial partner, and for leads also `phone_sanitized` equal to the number) the user may read, at most two `ids`. `False` for a user without VoiceML access |
| `voiceml_phone_log_call(number, direction, result, minutes=0, note="")`                   | Posts a call made elsewhere as an internal note on the one contact with `number`, else on a new contact named after it, and returns the contact's id. `direction` is `inbound` or `outbound`, `result` one of `answered`, `no_answer`, `busy`, `voicemail`, `minutes` an integer from 0 to 600, `note` at most 2,000 characters. Makes no `voiceml.call`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `voiceml_phone_activities()`                                                              | The current user's activities whose type is of the `phonecall` category, at most 50, by due date: `[{id, summary, note, date, state, res_model, res_id, res_name, number}]`, `summary` the type's name without one, `note` the first 200 characters as plain text, `number` the record's own phone number or its `partner_id`'s, or empty. `[]` for a user without VoiceML access                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `voiceml_phone_activity_reschedule(activity_id, date)`                                    | Sets the due date of one of the current user's call activities; VoiceML users, for their own call activity only                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `voiceml_phone_activity_done(activity_id, result="", add_summary=False, follow_up=False)` | Marks one of the current user's call activities done through `action_feedback`, with `result` (at most 2,000 characters) as feedback, followed by the summary of the latest call with the number that has one when `add_summary`; `follow_up` schedules a to-do "Follow up on the call" for the user, due the next day, on the same record. Any user, for their own call activity only                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |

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

### `sms.sms`, `sms.tracker`, `sms.composer`, `ir.attachment`, `mail.notification`, `mail.message`

| Model               | Field                    | Notes                                                                                                                                                                                                    |
| ------------------- | ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `sms.sms`           | `voiceml_number_id`      | The sender chosen for this message                                                                                                                                                                       |
| `sms.sms`           | `voiceml_company_id`     | Originating company: the message's `record_company_id`, or the composing company for message-less sends; kept for cron                                                                                   |
| `sms.sms`           | `voiceml_attachment_ids` | Immutable MMS snapshots queued with this message; validated passive files, copied to the message target's thread                                                                                         |
| `ir.attachment`     | `voiceml_sms_uuid`       | Binds a snapshot to its SMS uuid; the signed media URL uses it, surviving SMS cleanup for its lifetime. Only an administrator or the connector itself may change or delete an attachment that carries it |
| `ir.attachment`     | `voiceml_detached_at`    | When the snapshot's SMS was deleted (by Odoo's SMS garbage collection, by hand, or found missing by the hourly job); the hourly job deletes the snapshot one hour later, once its media URL has expired  |
| `sms.tracker`       | `voiceml_sid`            | The provider's Message SID, stored from the create response or bound by an early status callback                                                                                                         |
| `sms.tracker`       | `voiceml_company_id`     | The company that queued the message, set when the tracker is created                                                                                                                                     |
| `sms.tracker`       | `voiceml_checked`        | When the provider was last asked for this message's status                                                                                                                                               |
| `sms.tracker`       | `voiceml_status`         | VoiceML Last Status: the latest status the provider reported and Odoo applied                                                                                                                            |
| `sms.tracker`       | `voiceml_status_rank`    | VoiceML Status Rank: how far that status is; a status of a lower or equal rank is ignored, so a late callback never moves the message back                                                               |
| `sms.composer`      | `voiceml_number_id`      | **Send From**: one of the company's numbers that is not ignored                                                                                                                                          |
| `sms.composer`      | `voiceml_attachment_ids` | **Attachments**: validated files queued for outbound MMS                                                                                                                                                 |
| `sms.composer`      | `voiceml_sms`            | Computed: the current company has **Send SMS via the Voice Provider** on. Hides **Send From** otherwise.                                                                                                 |
| `mail.notification` | `sms_number`             | A standard field; the module adds an index, because inbound SMS looks the last conversation up by the sender's number                                                                                    |
| `mail.message`      | `voiceml_sms_number`     | SMS Number: the number of a text to or from one number, for the browser phone's conversations; indexed, read-only                                                                                        |
| `mail.message`      | `voiceml_sms_inbound`    | Received SMS: the text was received, not sent; read-only                                                                                                                                                 |

Inbound media uses the standard `mail.message.attachment_ids` relation and
`ir.attachment` on the conversation's target record; no separate media model is added.
`tools/media.py` validates the provider resource and streams each download within the
message's remaining byte budget before those attachments are posted. Outbound MMS copies
its validated files into immutable snapshots on `sms.sms.voiceml_attachment_ids` (with
`ir.attachment.voiceml_sms_uuid`) and copies readable files onto the message target;
`res.company._voiceml_mms_media_url` signs the provider fetch URL and
`_voiceml_mms_token_valid` verifies company, SMS uuid, attachment and expiry.

## Data records

| XML id                                          | What                                                                 |
| ----------------------------------------------- | -------------------------------------------------------------------- |
| `voiceml_connector.group_voiceml_user`          | VoiceML / User                                                       |
| `voiceml_connector.group_voiceml_admin`         | VoiceML / Administrator                                              |
| `voiceml_connector.group_voiceml_webhook`       | Technical group for webhooks                                         |
| `voiceml_connector.group_voiceml_relay`         | Technical group for the relay                                        |
| `voiceml_connector.user_voiceml_webhook`        | `__voiceml_webhook__`, inactive                                      |
| `voiceml_connector.user_voiceml_relay`          | `__voiceml_relay__`, active, no password                             |
| `voiceml_connector.cron_reconcile_status`       | Read unfinished call statuses (every 10 minutes)                     |
| `voiceml_connector.cron_fetch_audio`            | Download recordings and voicemail (hourly)                           |
| `voiceml_connector.cron_fetch_prices`           | Read call prices (every 5 minutes)                                   |
| `voiceml_connector.cron_load_sip`               | Load the SIP configuration of the companies that ask for it (hourly) |
| `voiceml_connector.cron_reconcile_sms_receipts` | Ask for missing SMS delivery receipts (every 10 minutes)             |
| `voiceml_connector.cron_analyze_recordings`     | Transcribe and summarize recorded calls (every 5 minutes)            |
| `voiceml_connector.cron_conference_cleanup`     | End browser conferences whose host did not join (every minute)       |
| `voiceml_connector.cron_queue_cleanup`          | Redirect queue callers whose wait timed out (every minute)           |
| `voiceml_connector.cron_cleanup_sms_media`      | Clean up expired detached SMS media (hourly)                         |
| `voiceml_connector.tool_*`                      | The nine agent tools                                                 |

What each job does is in [Architecture](architecture.md#scheduled-jobs).

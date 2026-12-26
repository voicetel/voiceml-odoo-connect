# AI voice agents

For the administrator configuring AI voice agents, and the operator whose numbers route
to them. Before: [Configuration](configuration.md) and [The relay service](relay.md).
Next: [SMS](sms.md) or [Known limitations](limitations.md).

An agent is a configured voice assistant. A caller reaches it by dialling a number
routed to it, or it calls a contact. The provider turns speech into text and text into
speech; the relay passes text between the provider and a language model; Odoo decides
what the agent may do.

Setting up the relay is covered in [Installation](installation.md#deploy-the-relay); the
agent's fields are listed in [Configuration](configuration.md#agents).

## How a conversation runs

1. The provider opens a WebSocket to the relay and sends `setup` with the Call SID. It
   speaks the agent's **welcome greeting** itself.
2. The relay asks Odoo for the session: system prompt, limits, tools, language model
   settings and what Odoo knows about the caller. Odoo gives the call to that session
   and to no other while it lasts; see
   [One session per call](relay.md#one-logical-session-one-socket-at-a-time).
3. Each time the caller finishes speaking, the provider sends the transcribed text. The
   relay adds it to the conversation and asks the language model for a reply, streaming
   the text back as it arrives so speech starts early.
4. When the model asks for a tool, the relay checks the arguments, calls Odoo, gives the
   result to the model and lets it continue. At most four tool calls are run per reply
   and at most three tool rounds happen per caller turn; after that the model must
   answer in words.
5. The session ends when the caller hangs up, the agent ends or transfers the call, or a
   limit is reached.
6. The relay asks the model for a two-sentence summary, unless the caller never spoke,
   and sends the transcript, the summary and the outcome to Odoo.

## What the model is told

The system message is built from:

- the agent's **system prompt**;
- "You are talking on a phone call. You already said: _the greeting_";
- "Reply in _language_, in short sentences ready to be spoken.";
- when the call has a contact: the contact's name, company name and number of open
  activities. On an inbound call that is the contact matched to the caller's number; on
  an outbound agent call it is the contact the call was placed for.

The model never receives an API key, a phone number list, or any record other than the
caller's own contact summary.

### Writing a system prompt

![The form of an AI voice agent: greeting, system prompt, enabled tools, handoff targets and limits](images/ai-agent.png)

- Say who the agent is, what it can help with and what it must not do.
- Name each handoff target and when to transfer to them. The model needs the user id for
  `transfer` and `schedule_callback`; list them, for example "Sales: user 7. Support:
  user 12."
- Tell it to keep replies short. Long replies are slow to speak and easy to interrupt.
- Tell it what to do with an unknown caller. Several tools need a matching contact (see
  below).
- If calls are recorded, say so in the welcome greeting.

The welcome greeting itself must say the caller is speaking with an AI; see
[Configuration](configuration.md#agents).

## Tools

Tools are a fixed list. An administrator enables them per agent. The model sees only the
enabled ones, with the schemas below. Arguments are validated twice: in the relay before
the request, and in Odoo before the tool runs.

| Tool                | Arguments                                                                   | What it does                                                                                                                                       | Needs                                                                                  |
| ------------------- | --------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| `find_contact`      | none                                                                        | Returns the caller's contact: name, company, number of open activities                                                                             |                                                                                        |
| `update_contact`    | `name` (1–200), `email` (valid address); at least one                       | Writes the name and/or email on the caller's contact. Refused when that contact has an Odoo login, or is the contact of one of your own companies. | A matching contact                                                                     |
| `create_record`     | `name` (1–200), `description` (up to 5,000); both required                  | Creates one record in the agent's Target Model, linked to the caller's contact, with the other party's number added to the description             | A Target Model on the agent                                                            |
| `schedule_callback` | `user_id`, `due_date` (`YYYY-MM-DD`, not in the past), `note` (up to 1,000) | Creates a to-do activity on the caller's contact for a handoff target                                                                              | A matching contact; a handoff target                                                   |
| `log_note`          | `note` (1–5,000)                                                            | Logs a note on the caller's contact                                                                                                                | A matching contact                                                                     |
| `transfer`          | `user_id`                                                                   | Ends the session and transfers the caller to that handoff target                                                                                   | A handoff target with a VoiceML Phone or **Ring Browser Phone**, not on Do Not Disturb |
| `end_call`          | none                                                                        | Ends the session; the caller then hears the goodbye                                                                                                |                                                                                        |
| `press_keys`        | `digits` (1–32 of `0-9`, `w`, `#`, `*`)                                     | Sends DTMF tones, for example to get through a phone menu on an outbound call                                                                      | Profile `send_digits`                                                                  |
| `switch_language`   | `language` (BCP-47)                                                         | Switches speech recognition and speech output to another language                                                                                  | Profile `language_switch`                                                              |

Rules that hold for every tool:

- A tool acts only on **the call's own contact**: on an inbound call the contact whose
  phone number equals the calling number, on an outbound agent call the contact the call
  was placed for. It can never read or change another contact.
- `transfer` and `schedule_callback` accept only users listed as the agent's **handoff
  targets** who belong to the call's company.
- `press_keys` and `switch_language` exist only while the provider profile allows them.
  **Interruptible** and **Speech Timeout** are shown and sent when the profile's
  `relay_attributes` honours them, as are the per-agent speech providers when the
  profile sets them per call (both default profiles do). Tools cannot be enabled on an
  agent otherwise, and they are not offered to the model.
- A refused tool, or invalid arguments, comes back to the model as an error it can react
  to; the call continues. When Odoo refuses a tool, its reason (up to 200 characters,
  for example "This user is not an available handoff target.") is passed to the model,
  so the agent can explain it.
- `schedule_callback` compares the due date with today in the agent's **Calling
  Timezone**, not in UTC.

### The caller's contact is matched by phone number

The contact is found from the caller's number. Caller ID is not proof of identity.
Before you enable `update_contact`, consider that anyone who presents a contact's number
can ask the agent to change that contact's name and email. The tool refuses a contact
that has an Odoo login, active or archived, so a forged number cannot redirect a
password reset ("A person must update a contact with a login."). It also refuses the
contact that represents one of your own companies, so that a call from the company's
main number cannot rename the company ("A person must update a company's own contact.").
Such contacts are changed by a person.

### Record targets

`create_record` needs a **Target Model** on the agent. The model must have:

- a chatter (it inherits `mail.thread`);
- a `name` field;
- a `description` or `comment` field, which receives the description;
- a `partner_id` or `parent_id` field pointing at contacts, which receives the caller's
  contact.

CRM leads, helpdesk tickets and project tasks fit. **Default Values** is a Python
dictionary literal applied to every record the agent creates, for example
`{'priority': '2'}`. Only stored fields of the model may be set, with plain values
(text, numbers, booleans, `None`); many2one fields take an id. Read-only computed
fields, relational fields that hold several records, binary fields and technical fields
are refused. The record's company is set to the call's company when the model has a
company field, and the record is created in the call's company. Unless **Default
Values** sets `user_id`, a record the agent creates belongs to nobody (a lead without a
salesperson), not to the relay's technical user.

The record is created by the relay's technical user, without the caller's rights. So
whoever sets **Target Model** and **Default Values** must be allowed to create records
of that model, to write those fields, and to read a record a default points at (a
project, a team); otherwise saving the agent is refused.

## Transfers

When the model calls `transfer`, the relay ends the session with `handoffData`
`{"action": "transfer", "user_id": N}`. The provider then asks Odoo what to do next, and
Odoo checks the target again before it dials: the user must be a handoff target of that
agent, belong to the company, and be reachable: an active internal user, not on Do Not
Disturb, with a VoiceML Phone, or **Ring Browser Phone** in a company whose browser
phone is set up. The transferred call rings like any call to that user, with screening
and voicemail, on the phone and the browser phone together. Odoo answers with the
goodbye instead when the agent has been archived in the meantime, or when the call is
not a call of that agent.

## Limits

| Limit                 | Where it is set             | What happens                                                              |
| --------------------- | --------------------------- | ------------------------------------------------------------------------- |
| Maximum call duration | Agent                       | The session ends and the caller hears the goodbye; outcome `max_duration` |
| Maximum turns         | Agent                       | Same, when the caller starts a turn past the limit; outcome `max_turns`   |
| Idle timeout          | Relay, `RELAY_IDLE_TIMEOUT` | Same, after that long with no input; outcome `idle`                       |
| Tool rounds per turn  | Fixed: 3                    | The next request tells the model to answer in words                       |
| Tool calls per reply  | Fixed: 4                    | Further calls in the same reply are not run; the model is told how many   |
| Length of one turn    | Fixed: 120 seconds          | The caller hears the apology and the call ends; outcome `error`           |
| Conversation history  | Fixed: the last 24 messages | Older turns are dropped from what the model sees                          |
| Message length        | Fixed: 4,000 characters     | Longer caller or agent messages are cut                                   |
| Waiting caller input  | Fixed: 64 events            | Further input is dropped until the agent catches up                       |

Outbound agent calls also carry the maximum duration as the provider's own time limit.

## Interruptions and key presses

- When the caller speaks over the agent, the provider sends `interrupt` with the part of
  the reply that was spoken. If the model's words for a reply have begun to arrive, the
  relay stops that reply and keeps only what the caller heard of it, which is nothing
  when none of it had been sent yet. If the reply was already complete, the relay
  shortens it in the conversation to what was heard, and the transcript gets a line
  "(caller interrupted after: …)".
- Each key the caller presses reaches the model as a turn reading "(caller pressed 5)",
  and appears in the transcript as "Caller: (caller pressed 5)".

## When something fails

The caller hears "I am sorry, something went wrong. Please call again later." and the
call ends with the outcome `error` when:

- the language model request fails, or its stream reports an error;
- the model returns an empty reply;
- the model's reply after the last tool round has tool calls but no words;
- one turn takes longer than 120 seconds;
- the relay itself hits an internal fault.

A session the provider reports as failed (`SessionStatus=failed` on the `<Connect>`
action) gets the outcome `error` too, unless it already has an outcome other than
`disconnected`; the caller hears the goodbye.

The outcome is `disconnected` when the relay lost the session's connection without the
call having ended: the provider closed it in another way than after a hangup, the
connection dropped, or the relay was stopped. The transcript up to that moment is
stored. `disconnected` is the one outcome that is not final. With
`applicationReconnect="true"`, the provider reconnects the same `sessionId` with
`connectionType="reconnect"`; the relay restores the conversation and replaces the
disconnected checkpoint with the cumulative result. A different logical session can also
follow while the call is in progress, in which case its transcript and summary are added
to the first one's and its outcome replaces `disconnected`. An answering machine
reported afterwards still gives `machine`. `completed` is kept for a call the provider
closed in the ordinary way, as after the caller hung up. The rules are in
[Finishing](relay.md#finishing).

## Outbound agent calls

Place one from a contact (**AI Call**, then **Call the Contact** on an agent), or from
code such as an automation rule:

```python
agent = env["voiceml.agent"].browse(3)
call = record.voiceml_agent_call(agent)  # record is a res.partner
```

The method returns the `voiceml.call` record. It raises a `UserError` when a check
fails; the checks are listed in [Call routing](call-routing.md#outbound-agent-call).

### Consent

The call is refused unless the contact's **AI Call Consent** type, source, date and
scope are all filled, the date is not in the future, and **Consent Revoked** is empty.
Every change to these fields is logged in the contact's chatter. The fields are a
record-keeping gate. Whether the recorded consent is legally sufficient for a particular
call is for you to decide.

### Calling window

The call is refused outside the agent's calling window. The window is evaluated in the
agent's **Calling Timezone**, so set it to match the people the agent calls.

**Use the Contact's Timezone** makes the window follow the contact's own timezone when
the contact has one, and the Calling Timezone otherwise. Leave it off unless your
contacts' timezones are maintained: Odoo fills a new contact's timezone with the
timezone of the user who creates it, not the contact's.

### Answering machines

Outbound agent calls ask the provider for answering machine detection in the background.
The agent starts its greeting at once; when the provider reports a machine or fax, the
call is ended and its outcome is `machine`.

## Recording agent calls

With **Record Calls** on, Odoo asks the provider to start recording when the session
starts. It asks once per call, even if the session starts again. The recording is
downloaded and attached to the call like any other. Nothing announces the recording to
the caller; put the notice in the welcome greeting where the law requires one.

## What is stored after a call

On the `voiceml.call` record: the agent, the outcome, the handoff target if the call was
transferred, the transcript and the summary. Transcripts are plain text and visible to
anyone who can read the call. A transcript is made of these lines:

| Line                            | Meaning                                                                                              |
| ------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `Caller: …`                     | What the caller said                                                                                 |
| `Caller: (caller pressed N)`    | A key press                                                                                          |
| `Agent: …`                      | What the agent said, cut to what was heard if the caller interrupted it while it was being generated |
| `Agent: used <tool>`            | A tool call that was sent to Odoo                                                                    |
| `(caller interrupted after: …)` | The caller spoke over a reply that was already complete                                              |

![A call answered by an AI voice agent, with the outcome, the transcript and the summary](images/ai-agent-call.png)

Agent calls are not sent to recorded-call analysis; their transcript and summary always
come from the relay.

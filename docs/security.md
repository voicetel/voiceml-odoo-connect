# Security model

## Trust boundaries

| Party          | Reaches                                                                                              | Trusted for                                                                                | How it is authenticated                           |
| -------------- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ | ------------------------------------------------- |
| Provider       | `/voiceml/webhook/*`, the relay's `/ws/`                                                             | That a request really concerns the account                                                 | `X-Twilio-Signature` (HMAC-SHA1 with the API key) |
| Caller         | Nothing directly                                                                                     | Nothing. Speech, key presses and SMS text are data.                                        | Not authenticated; caller ID can be forged        |
| Language model | Nothing directly                                                                                     | Nothing. Its output is validated before any effect.                                        |                                                   |
| Relay          | Four methods on `voiceml.call`                                                                       | Running tools for calls that exist                                                         | An API key of the relay technical user            |
| Browser phone  | Two methods on `res.users`, one on `voiceml.call` (with the Twilio add-ons: one method more on each) | Nothing. What it reports about a call is checked against the provider before it is logged. | The Odoo session of its user                      |
| Odoo users     | The Odoo interface                                                                                   | What their groups allow                                                                    | Odoo sign-in                                      |

## Groups

| Group                   | Implies        | Purpose                                                                            |
| ----------------------- | -------------- | ---------------------------------------------------------------------------------- |
| VoiceML / User          | Internal User  | Click-to-call, the browser phone, own calls, own preferences, outbound agent calls |
| VoiceML / Administrator | VoiceML / User | Configuration and every call                                                       |
| VoiceML Webhook         | nothing        | Held only by the webhook technical user                                            |
| VoiceML Relay           | nothing        | Held only by the relay technical user                                              |

Odoo's Settings group implies VoiceML / Administrator.

Some actions need more than the group that can open the form:

| Action                                                                     | Needs                           |
| -------------------------------------------------------------------------- | ------------------------------- |
| **Sync Account**, **Get Balance**                                          | VoiceML / Administrator         |
| **Route Calls** on a SIP domain, **Rotate Password** on an extension       | VoiceML / Administrator         |
| Reading or writing the API key, the LLM API key or an extension's password | Settings (system administrator) |
| Changing the provider, the API host, the LLM base URL or the relay URL     | Settings (system administrator) |

The last row exists because those four values decide where the API key and the language
model key are sent. A VoiceML administrator who could point the API host or the LLM base
URL at a server of their own would receive a key they are not allowed to read. A change
by anyone else is refused with "Only system administrators can change the provider, the
API host, the LLM base URL and the relay URL."

## Access rights

R = read, W = write, C = create, D = delete.

| Model                         | User | Administrator | Webhook | Relay | Settings |
| ----------------------------- | ---- | ------------- | ------- | ----- | -------- |
| `voiceml.number`              | R    | RWCD          | R       |       |          |
| `voiceml.holiday`             | R    | RWCD          | R       |       |          |
| `voiceml.app`                 |      | RWCD          | R       |       |          |
| `voiceml.caller.id`           | R    | RWCD          | RW      |       |          |
| `voiceml.call`                | R    | RWCD          | RWC     |       |          |
| `voiceml.agent`               | R    | RWCD          | R       |       |          |
| `voiceml.agent.tool`          | R    | R             |         |       |          |
| `voiceml.menu`                | R    | RWCD          | R       |       |          |
| `voiceml.menu.option`         | R    | RWCD          | R       |       |          |
| `voiceml.sip.domain`          |      | RWCD          | R       |       |          |
| `voiceml.sip.credential.list` |      | RWCD          | R       |       |          |
| `voiceml.sip.credential`      |      | RWCD          | R       |       |          |
| `voiceml.browser.call`        |      |               |         |       | RWCD     |
| `voiceml.twilio.call`         |      |               |         |       | RWCD     |
| `res.partner`                 |      |               | R       |       |          |

The relay user has no access rights on any model. Plain VoiceML users cannot read the
SIP models: a user gets their own extension's registration values through
`res.users.voiceml_webphone()` and nothing else. `voiceml.browser.call` is a technical
queue that only the Settings group can open; so is `voiceml.twilio.call`, the dial
tickets of the Twilio add-on. The `res.partner` row is what this module grants; users
keep whatever access to contacts their other groups give them.

Although VoiceML administrators may create SIP records, the SIP forms and lists have no
**New** button: domains, credential lists and extensions come from Sync.

## Record rules

| Rule                                                                                                             | Applies to              | Domain                                                                                    |
| ---------------------------------------------------------------------------------------------------------------- | ----------------------- | ----------------------------------------------------------------------------------------- |
| Multi-company, on numbers, apps, caller IDs, agents, calls, menus, SIP domains, credential lists and credentials | Everyone                | `company_id in company_ids`                                                               |
| Multi-company, on menu options                                                                                   | Everyone                | `menu_id.company_id in company_ids`                                                       |
| Own calls                                                                                                        | VoiceML / User          | `user_id = user.id` or `handoff_target_id = user.id` or `ring_user_ids` contains the user |
| All calls                                                                                                        | VoiceML / Administrator | everything                                                                                |

A user therefore sees the calls where they are the **User**, calls an agent transferred
to them, and calls that rang a ring group they were a member of at the time. Other calls
answered by an agent are visible to administrators.

The rules are loaded once and are not overwritten by a module update. Databases
installed before 19.0.1.1.0 get the ring-group clause of the own-calls rule from the
19.0.1.1.0 migration, which runs when the module is upgraded.

## Technical users

| User                  | State                    | Holds           | Used for                                                          |
| --------------------- | ------------------------ | --------------- | ----------------------------------------------------------------- |
| `__voiceml_webhook__` | Inactive, cannot sign in | VoiceML Webhook | Every webhook runs as this user, limited to the request's company |
| `__voiceml_relay__`   | Active, no password      | VoiceML Relay   | The relay's API key belongs to this user                          |

Neither is an internal user. Both belong to every company; the module keeps that true
when it is installed and when a company is created.

## Secrets

| Secret                 | Stored                                      | Readable by            | Leaves Odoo                                                                                                                                |
| ---------------------- | ------------------------------------------- | ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| Provider API key       | `res.company.voiceml_api_key`               | System administrators  | Only as HTTP Basic authentication to the API host                                                                                          |
| Language model key     | `res.company.voiceml_llm_key`               | System administrators  | To the relay, in `voiceml_relay_start`, for a live session; and as a bearer header to the LLM base URL from the recorded-call analysis job |
| SIP extension password | `voiceml.sip.credential.password`           | System administrators  | To the provider when it is rotated; to the browser of the extension's own user, so the browser phone can register                          |
| Twilio signing key     | `res.company.voiceml_twilio_signing_secret` | System administrators  | Never: it signs the five-minute access tokens of the browser phone on Twilio                                                               |
| Relay's Odoo API key   | The relay's environment                     | Whoever runs the relay | Only as a bearer header to Odoo                                                                                                            |

None of the company keys is copied when a company is duplicated, and none is logged.
Error messages shown to users never include credentials. The keys and the extension
passwords are stored as ordinary database values, like other Odoo credentials; protect
database dumps accordingly.

An extension's password is generated by Odoo (**Rotate Password**) and stored so that
the browser phone can sign in. `res.users.voiceml_webphone()` returns it only to the
user the extension is mapped to, in the current company. When an extension is mapped to
another user, the stored password is cleared, so the new user never receives the
previous user's password.

### Recorded-call analysis

With **Transcribe and Summarize Recorded Calls** on, Odoo sends data to the model API
behind the company's LLM base URL:

- the stored recording of each analysed call, as a WAV file, unless the provider already
  has a transcription of it;
- the transcript, for the summary;
- the LLM API key, as a bearer header, when one is set.

Only completed calls with a stored recording that were created in the last seven days
and were not answered by an AI agent are sent. Decide whether that API may receive call
audio before you switch the analysis on, and tell callers what the law requires. Because
the LLM base URL decides where recordings go, only a system administrator can change it.

## Webhook authentication

- The signature is checked before any parameter is used. There is no switch to disable
  the check.
- The signing key is the API key of the company whose Account SID is in the request, so
  one company's provider account cannot forge requests for another.
- The signed URL is rebuilt from Odoo's configured base URL, not from request headers,
  so a forged `Host` header cannot help an attacker.
- A base URL that is not `https://` fails every check.
- Failures answer `403` with an empty body and reveal nothing about the cause.
- Signatures longer than 128 characters are refused without computing anything.

## Input handling

| Input                          | Treatment                                                                                                                                           |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Form parameters                | At most 100, names by pattern, values cut at 1,600 characters (`TranscriptionText` at 20,000)                                                       |
| SIDs, phone numbers, statuses  | Strict patterns and allow-lists; anything else is ignored                                                                                           |
| `HandoffData`                  | Parsed as JSON and checked against a closed schema                                                                                                  |
| SMS body                       | Converted to escaped HTML; never interpreted as markup                                                                                              |
| Media URLs                     | At most ten; kept only when they start with `https://`; shown as links; never fetched                                                               |
| SIP `To` address               | Matched against a strict pattern; only the username and the domain are used                                                                         |
| Numbers from the browser phone | Formatted and checked by the server; a call is logged only after the provider confirms it                                                           |
| Twilio dial ticket             | 32 random characters, single-use, two minutes. The TwiML App request is answered from the ticket and must come from the client identity of its user |
| Model API answers              | A transcript or summary must be non-empty text; cut at 100,000 and 8,000 characters                                                                 |
| Markup templates               | Rendered in `jinja2.sandbox.SandboxedEnvironment` with autoescaping                                                                                 |
| Python apps                    | Run through Odoo's `safe_eval` with only `E` and `params`                                                                                           |
| Method apps                    | The method name must match `voiceml_route_*`; it runs as the webhook user                                                                           |
| Default values                 | Parsed with `ast.literal_eval`; only stored scalar fields of the target model                                                                       |
| Tool arguments                 | JSON-Schema checked in the relay and again in Odoo                                                                                                  |
| TwiML output                   | Built with `xml.etree`; characters XML 1.0 cannot carry are removed                                                                                 |

## The relay's surface in Odoo

The relay can call four methods and nothing else:

1. Each method first checks that the caller holds the VoiceML Relay group.
2. The Call SID must match the SID pattern.
3. The call must be an agent call in one of the relay user's companies.
4. To start a session or run a tool, the call must not have ended or have an outcome. A
   tool must be in the fixed list, enabled on the call's agent and allowed by the
   provider profile, and its arguments must match its schema.
5. Each tool handler is bound to that one call: it acts on the call's contact, the
   agent's record target and the agent's handoff targets only.

Because the relay user has no access rights, the tool handlers run with elevated rights
after those checks. What limits them is the handler code, not the user's permissions.
Treat the relay's API key as a sensitive credential: it can run the enabled tools for
any agent call it knows the SID of.

## Where rights are elevated

Elevation is used only where a technical user must touch something it cannot read or
write, and each place is narrow:

| Where                                                                                                         | Why                                                                                                                                                                                           |
| ------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Finding the company and its key; reading the provider settings to build a REST client                         | The request has no user yet; ordinary users cannot read the keys                                                                                                                              |
| Keeping the technical users in every company                                                                  | Companies and users are administrator records                                                                                                                                                 |
| Reading the routed user's phone, screening flag and greeting, a ring group's members and a menu option's user | The webhook user cannot read users                                                                                                                                                            |
| Reading an agent's handoff targets, the company's relay URL and its voicemail transcription switch            | The webhook user cannot read users or companies                                                                                                                                               |
| Storing a ring group's members on the call                                                                    | The webhook user cannot read users                                                                                                                                                            |
| Logging the call's note on a contact; notifying users of a missed call or a voicemail                         | The webhook user cannot write contacts or send notifications                                                                                                                                  |
| Creating a contact and a target record for a call (**Create a Record From Calls**), and linking them          | The webhook user cannot write business records. From the **Create Record** button the record is created with the user's own rights; only the contact and the link are written with elevation. |
| Reading the linked record's model name                                                                        | Users cannot read `ir.model`                                                                                                                                                                  |
| Triggering the download, browser-call and analysis jobs                                                       | Scheduled jobs are administrator records                                                                                                                                                      |
| Inbound SMS: finding the target, creating a contact, posting                                                  | The webhook user cannot write business records                                                                                                                                                |
| SMS status and receipt reconciliation: updating the tracker, marking the SMS for deletion                     | Trackers are administrator-only technical records                                                                                                                                             |
| Sending SMS: reading the chosen sender and the default number                                                 | The sending user may not read the SMS rows or the company settings                                                                                                                            |
| Showing **Send From** only when the company sends through VoiceML                                             | Users cannot read that company setting                                                                                                                                                        |
| Click-to-call and outbound agent calls: writing the call row                                                  | Users have read-only access to calls                                                                                                                                                          |
| Browser calls: queuing the call, reading the user's own extension, and the job that confirms calls            | Users cannot read SIP credentials or the queue                                                                                                                                                |
| Twilio browser calls: issuing a dial ticket, and the three webhooks                                           | Users cannot read dial tickets. The webhooks run as the webhook user and use the superuser for the ticket only                                                                                |
| `voiceml_twilio_inbound`: the user's browser identity on the call's `<Dial>`                                  | The webhook user has no access to `res.users`; the opt-in and the identity are read as the superuser                                                                                          |
| Storing the balance; storing a rotated extension password; clearing the password of a remapped extension      | The fields are restricted to system administrators or read-only                                                                                                                               |
| Checking a user's own caller ID choice                                                                        | The check must see caller IDs the user may not                                                                                                                                                |
| The recorded-call analysis job                                                                                | It runs as a scheduled job over every company's calls                                                                                                                                         |
| The relay's company check, call lookup and tool handlers                                                      | The relay user has no access rights                                                                                                                                                           |
| `voiceml_crm`: finding the one matching lead, linking it, logging the call's note on it                       | The webhook user has no CRM access. The lookup is limited to active, open leads of the call's company with exactly the other party's number.                                                  |
| `voiceml_crm`: the lead of a browser call                                                                     | Looked up as the user who placed the call (`with_user`), so their own CRM access decides                                                                                                      |

## Things to decide before going live

- **Caller ID is not identity.** The agent finds the caller's contact from the calling
  number. `update_contact` never changes a contact that has an Odoo login; for other
  contacts, enable it only where a wrong or forged caller ID cannot do harm.
- **Admin-authored code.** Python and method apps run code an administrator wrote,
  inside a call. Only VoiceML administrators can create apps.
- **Outbound destinations.** Click-to-call and the browser phone dial any valid number.
  Restrict international or premium destinations in the provider's console.
- **Recordings and the model API.** Recorded-call analysis uploads call audio and
  transcripts to the configured model API. See
  [Recorded-call analysis](#recorded-call-analysis).
- **Extension passwords.** They are stored so the browser phone can register, and reach
  the browser of the extension's user. Rotate one when a user leaves or changes role.
- **Recording and AI disclosure.** The greeting check and the consent fields support
  your compliance process; they do not replace it.
- **Transcripts.** Call transcripts, voicemail transcripts and summaries can contain
  personal data and are kept until you delete them.
- **The relay's network position.** Expose only the relay's WebSocket port, behind TLS.
  Keep `RELAY_ODOO_URL` on `https` or a private network.

## Reporting a vulnerability

Report security problems privately to the maintainers through the repository's security
advisory form rather than in a public issue.

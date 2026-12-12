# Security model

## Trust boundaries

| Party          | Reaches                                  | Trusted for                                         | How it is authenticated                           |
| -------------- | ---------------------------------------- | --------------------------------------------------- | ------------------------------------------------- |
| Provider       | `/voiceml/webhook/*`, the relay's `/ws/` | That a request really concerns the account          | `X-Twilio-Signature` (HMAC-SHA1 with the API key) |
| Caller         | Nothing directly                         | Nothing. Speech, key presses and SMS text are data. | Not authenticated; caller ID can be forged        |
| Language model | Nothing directly                         | Nothing. Its output is validated before any effect. |                                                   |
| Relay          | Four methods on `voiceml.call`           | Running tools for calls that exist                  | An API key of the relay technical user            |
| Odoo users     | The Odoo interface                       | What their groups allow                             | Odoo sign-in                                      |

## Groups

| Group                   | Implies        | Purpose                                                         |
| ----------------------- | -------------- | --------------------------------------------------------------- |
| VoiceML / User          | Internal User  | Click-to-call, own calls, own preferences, outbound agent calls |
| VoiceML / Administrator | VoiceML / User | Configuration and every call                                    |
| VoiceML Webhook         | nothing        | Held only by the webhook technical user                         |
| VoiceML Relay           | nothing        | Held only by the relay technical user                           |

Odoo's Settings group implies VoiceML / Administrator.

## Access rights

R = read, W = write, C = create, D = delete.

| Model                         | User | Administrator | Webhook | Relay |
| ----------------------------- | ---- | ------------- | ------- | ----- |
| `voiceml.number`              | R    | RWCD          | R       |       |
| `voiceml.app`                 |      | RWCD          | R       |       |
| `voiceml.caller.id`           | R    | RWCD          | RW      |       |
| `voiceml.call`                | R    | RWCD          | RWC     |       |
| `voiceml.agent`               | R    | RWCD          | R       |       |
| `voiceml.agent.tool`          | R    | R             |         |       |
| `voiceml.menu`                | R    | RWCD          | R       |       |
| `voiceml.menu.option`         | R    | RWCD          | R       |       |
| `voiceml.sip.domain`          | R    | RWCD          | R       |       |
| `voiceml.sip.credential.list` | R    | RWCD          | R       |       |
| `voiceml.sip.credential`      | R    | RWCD          | R       |       |
| `res.partner`                 |      |               | R       |       |

The relay user has no access rights on any model.

## Record rules

| Rule                                                                              | Applies to              | Domain                                               |
| --------------------------------------------------------------------------------- | ----------------------- | ---------------------------------------------------- |
| Multi-company, on numbers, apps, caller IDs, agents, calls, menus and SIP records | Everyone                | `company_id in company_ids`                          |
| Own calls                                                                         | VoiceML / User          | `user_id = user.id` or `handoff_target_id = user.id` |
| All calls                                                                         | VoiceML / Administrator | everything                                           |

A user therefore sees the calls where they are the **User**, and calls an agent
transferred to them. Other calls answered by an agent are visible to administrators.

## Technical users

| User                  | State                    | Holds           | Used for                                                          |
| --------------------- | ------------------------ | --------------- | ----------------------------------------------------------------- |
| `__voiceml_webhook__` | Inactive, cannot sign in | VoiceML Webhook | Every webhook runs as this user, limited to the request's company |
| `__voiceml_relay__`   | Active, no password      | VoiceML Relay   | The relay's API key belongs to this user                          |

Neither is an internal user. Both belong to every company; the module keeps that true
when it is installed and when a company is created.

## Secrets

| Secret               | Stored                        | Readable by            | Leaves Odoo                                                |
| -------------------- | ----------------------------- | ---------------------- | ---------------------------------------------------------- |
| Provider API key     | `res.company.voiceml_api_key` | System administrators  | Only as HTTP Basic authentication to the provider          |
| Language model key   | `res.company.voiceml_llm_key` | System administrators  | To the relay, in `voiceml_relay_start`, for a live session |
| Relay's Odoo API key | The relay's environment       | Whoever runs the relay | Only as a bearer header to Odoo                            |

Neither Odoo key is copied when a company is duplicated, and neither is logged. Error
messages shown to users never include credentials. The keys are stored as ordinary
database values, like other Odoo credentials; protect database dumps accordingly.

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

| Input                         | Treatment                                                                     |
| ----------------------------- | ----------------------------------------------------------------------------- |
| Form parameters               | At most 100, names by pattern, values cut at 1,600 characters                 |
| SIDs, phone numbers, statuses | Strict patterns and allow-lists; anything else is ignored                     |
| `HandoffData`                 | Parsed as JSON and checked against a closed schema                            |
| SMS body                      | Converted to escaped HTML; never interpreted as markup                        |
| Media URLs                    | Kept only when they start with `https://`; shown as links; never fetched      |
| Markup templates              | Rendered in `jinja2.sandbox.SandboxedEnvironment` with autoescaping           |
| Python apps                   | Run through Odoo's `safe_eval` with only `E` and `params`                     |
| Method apps                   | The method name must match `voiceml_route_*`; it runs as the webhook user     |
| Default values                | Parsed with `ast.literal_eval`; only stored scalar fields of the target model |
| Tool arguments                | JSON-Schema checked in the relay and again in Odoo                            |
| TwiML output                  | Built with `xml.etree`; characters XML 1.0 cannot carry are removed           |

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

| Where                                                          | Why                                               |
| -------------------------------------------------------------- | ------------------------------------------------- |
| Finding the company and its key                                | The request has no user yet                       |
| Reading the routed user's phone, screening flag and greeting   | The webhook user cannot read users                |
| Reading an agent's handoff targets and the company's relay URL | The webhook user cannot read users or companies   |
| Logging the call summary on a contact                          | The webhook user cannot write contacts            |
| Triggering the download job                                    | Scheduled jobs are administrator records          |
| Inbound SMS: finding the target, creating a contact, posting   | The webhook user cannot write business records    |
| SMS status: updating the tracker                               | Trackers are administrator-only technical records |
| Click-to-call and outbound agent calls: writing the call row   | Users have read-only access to calls              |
| The relay's call lookup and tool handlers                      | The relay user has no access rights               |

## Things to decide before going live

- **Caller ID is not identity.** The agent finds the caller's contact from the calling
  number. `update_contact` never changes a contact that has an Odoo login; for other
  contacts, enable it only where a wrong or forged caller ID cannot do harm.
- **Admin-authored code.** Python and method apps run code an administrator wrote,
  inside a call. Only VoiceML administrators can create apps.
- **Outbound destinations.** Click-to-call dials any valid number. Restrict
  international or premium destinations in the provider's console.
- **Recording and AI disclosure.** The greeting check and the consent fields support
  your compliance process; they do not replace it.
- **Transcripts.** Call transcripts can contain personal data and are kept until you
  delete them.
- **The relay's network position.** Expose only the relay's WebSocket port, behind TLS.
  Keep `RELAY_ODOO_URL` on `https` or a private network.

## Reporting a vulnerability

Report security problems privately to the maintainers through the repository's security
advisory form rather than in a public issue.

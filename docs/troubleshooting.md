# Troubleshooting

Start with the symptom. Each entry gives the likely causes in the order worth checking.

## Where to look

| Source                                       | What it shows                                                 |
| -------------------------------------------- | ------------------------------------------------------------- |
| The provider's console                       | Each webhook request and the HTTP status Odoo answered        |
| Odoo's server log                            | Warnings from `odoo.addons.voiceml_connector`, and tracebacks |
| The relay's standard error                   | One JSON line per warning or error                            |
| **VoiceML › Calls**                          | Whether a call was logged, its status and its agent outcome   |
| **Settings › Technical › Scheduled Actions** | When the two VoiceML jobs last ran                            |

## Webhooks

### Every webhook answers 403

The signature check failed. The response is deliberately empty.

1. **The base URL.** `web.base.url` must be exactly the public address the provider
   calls, starting with `https://`. If it shows `http://` or an internal name, fix it
   and set `web.base.url.freeze` to `True`.
2. **The proxy.** The provider signs the URL it requested. A proxy that changes the path
   or drops the query string breaks the signature.
3. **The key.** The API key in **Settings › VoiceML** must be the key the provider signs
   with. On Twilio that is the Auth Token, not an API key secret.
4. **The account.** The request's `AccountSid` must equal the company's Account SID. A
   request from another account, or a sub-account, is refused.

### A webhook answers 404

The module is not installed in the database that received the request, or the request
reached a different database. With several databases, make sure the provider's hostname
selects the right one (`dbfilter`).

### A caller is hung up on by an app

A call-flow app failed during the call. Odoo's log has "App _id_ failed" with the error.
Fix the template, snippet or method.

### A webhook answers 500

Look for the traceback in Odoo's log. If it says the provider profile is invalid, the
log names the file and the problem.

### Saving a number fails

| Message                                           | Cause                                                |
| ------------------------------------------------- | ---------------------------------------------------- |
| Odoo's base URL must use https for VoiceML.       | `web.base.url` is not `https://`                     |
| Set the VoiceML Account SID and API key first.    | The account is not configured                        |
| The provider rejected the Account SID or API key. | Wrong credentials, or the wrong provider or API host |
| Could not reach the provider; check the API host. | Odoo cannot reach the API host                       |
| Route a number to one destination only.           | More than one of user, app and agent is set          |

## Calls

### The number says "Sorry, this number cannot take calls right now."

The number has no destination, or the `To` number in the request is not one of the
company's synced numbers. Open the number and set a destination; press **Sync Account**
if the number is missing.

### The user's phone does not ring

1. The user has no **VoiceML Phone**: the caller goes straight to voicemail.
2. The number is in a form the provider will not dial; it must be E.164.
3. The provider refuses the destination (geographic permissions, an unverified number on
   a trial account). Check the provider's console.

### The user answers but is never connected

With **Screen Calls** on, the user must press **1** within ten seconds. If they hear no
prompt, check that `/voiceml/webhook/screen/<id>` answers `200` in the provider's
console.

### A caller is cut off instead of reaching voicemail

Voicemail is offered when the dial ends as `no-answer`, `busy` or `failed`, or when the
provider reports `DialBridged=false`. Check the parameters of the request to
`/voiceml/webhook/dial/<id>` in the provider's console.

### Calls are not logged, or stay "Queued"

The status callback is not arriving. Open the number and save it again to push the
callback URL, then check the provider's console for requests to
`/voiceml/webhook/call-status`. Click-to-call calls stay Queued until they end, because
only the final status is requested for them.

### Click-to-call does nothing or shows an error

See the table in the [User guide](user-guide.md#make-a-call). If the user's phone rings
but the destination never does, the user did not press 1, or the caller ID is not valid
for the account.

## Recordings and voicemail

### A recording never appears on the call

1. Open **Scheduled Actions** and check that "VoiceML: download recordings and
   voicemail" is active and has run.
2. If the call shows **Listen**, the download failed five times, the provider no longer
   has the file, or the file was larger than `voiceml_connector.max_recording_bytes`.
   Odoo's log has a warning naming the Recording SID and the reason.
3. If neither the attachment nor **Listen** is shown, the recording callback never
   arrived; check the provider's console for `/voiceml/webhook/recording` or
   `/voiceml/webhook/voicemail`.

### "This recording is gone from the provider."

The provider no longer has the file and Odoo never stored it. It cannot be recovered.

## Prices and balance

- **Prices stay empty.** **Fetch Call Prices** must be on for the company. Only calls
  with status Completed, ended in the last seven days, are priced, 50 per company every
  five minutes. The provider may take a few minutes to price a call.
- **Get Balance fails.** The message says why: credentials, permissions, or the API
  host.

## SMS

### Messages are not sent

| Failure reason                                             | Fix                                                                                |
| ---------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| Choose a default VoiceML number and use an https base URL. | Set the Default SMS Number; check `web.base.url`                                   |
| Wrong number format                                        | The recipient's number is invalid                                                  |
| The provider refused the request: …                        | Read the provider's message; often an unregistered sender or a blocked destination |

If messages still leave through another provider, **Send SMS via VoiceML** is off for
the company the record belongs to.

### Status never changes from Pending

The delivery callback is not arriving or not matching. Check the provider's console for
`/voiceml/webhook/sms-status/<uuid>`. A `403` there is the signature problem above.

### Replies do not land where expected

See [Inbound routing](sms.md#inbound-routing) and the notes under
[Known limitations](limitations.md#sms).

## AI agents

### The caller hears the greeting, then the call drops

The provider spoke the greeting but the relay session failed. In order:

1. **Handshake.** `curl -i https://<relay host>/health` must answer `200`. Then look for
   `handshake_refused` in the relay's log.
   - The company's **Relay URL** must match the public address exactly: scheme `wss`,
     host, port if any, and path prefix if any.
   - The proxy must pass the `Host` and `X-Twilio-Signature` headers through unchanged.
   - If the company has no Relay URL at all, the caller hears "Sorry, this call cannot
     be connected." instead of the greeting.
2. **Odoo unreachable.** `verify_unavailable` in the relay's log: check
   `RELAY_ODOO_URL`, `RELAY_ODOO_DB` and the network path.
3. **Wrong or missing API key.** `verify_unavailable` with status 401, or
   `start_refused`: mint a key for the relay user again.
4. **Session refused.** `start_refused` with any other status: the company's language
   model settings are incomplete, the agent is archived, or the call already has an
   outcome.

### The agent answers "I am sorry, something went wrong."

`model_error` in the relay's log. The language model request failed: wrong base URL,
wrong model name, wrong key, or the endpoint does not stream in OpenAI's format. Test
the endpoint with `curl` using the same base URL, model and key.

### The agent never uses a tool

- The tool is not enabled on the agent.
- `press_keys` and `switch_language` are unavailable under the VoiceML profile.
- The model does not support function calling.
- The system prompt does not tell the agent when to use it, or lacks the user ids for
  transfers and callbacks.

### A tool always fails

`tool_refused` in the relay's log, and the model is told the tool could not be run.
Common causes: the caller matches no contact (several tools need one), the agent has no
Target Model, or the user id is not one of the agent's handoff targets.

### Transfers do not happen

The agent ended the call with a goodbye instead. The target must be a handoff target of
that agent, belong to the company and have a VoiceML Phone; otherwise Odoo treats the
request as a hang-up.

### No transcript or summary

- **Neither**: the relay could not deliver them (`finish_failed`), or its process was
  killed during the call.
- **Transcript but no summary**: the summary request to the language model failed. See
  [Known limitations](limitations.md#relay).

### An outbound agent call is refused

The message says which check failed; see the
[User guide](user-guide.md#call-a-contact-with-an-ai-agent).

## The relay does not start

It prints one line and exits with status 2:

| Message                                  | Fix                               |
| ---------------------------------------- | --------------------------------- |
| RELAY_ODOO_API_KEY is required           | Set the variable                  |
| RELAY_ODOO_URL must be an http(s) origin | Use scheme and host only, no path |
| RELAY_BIND must be host:port             | For example `0.0.0.0:8765`        |
| _NAME_ must be a number / at least _n_   | Fix that variable                 |

A healthy start logs one `listening` line.

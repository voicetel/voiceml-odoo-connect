# Going live

For the administrator preparing a production deployment. Before:
[Configuration](configuration.md) or [Installation](installation.md). Next:
[Known limitations](limitations.md) and [Troubleshooting](troubleshooting.md).

Follow the links to each canonical page for detail rather than relying on this summary
alone.

## Decisions to make before going live

Settle the full list in
[Things to decide before going live](security.md#things-to-decide-before-going-live) and
what the connector deliberately leaves out in
[Out of scope by design](limitations.md#out-of-scope-by-design) before live callers
arrive. Decide in particular:

- **Copies and signing keys.** Neutralise database copies before they run (see
  [Backup and copies](#backup-and-copies)), and use a browser signing key created for
  this Odoo: its secret alone signs access tokens for the account
  ([The browser phone](security.md#the-browser-phone)).
- **Agent authority and admin code.** Caller ID can be forged: enable `update_contact`
  only where a wrong match cannot do harm
  ([The caller's contact is matched by phone number](ai-agents.md#the-callers-contact-is-matched-by-phone-number)).
  Python and method apps run administrator-written code inside calls, and **Enabled
  Tools** and **Handoff Targets** bound an agent's reach
  ([Agents](configuration.md#agents)).
- **Destinations and call scope.** Restrict international or premium dialling in the
  provider's console, and check the SIP and BYOC boundaries in
  [Out of scope by design](limitations.md#out-of-scope-by-design) before promising call
  flows around them.
- **Recording, disclosure and consent.** **Record Browser Calls** defaults to **Off**,
  its optional tone is not sent on Twilio, and an agent's **Record Calls** announces
  nothing to the caller ([Recording](configuration.md#recording),
  [Recording agent calls](ai-agents.md#recording-agent-calls)). Put legal notices in a
  greeting or at the start of a call
  ([Writing a system prompt](ai-agents.md#writing-a-system-prompt)). Treat
  [Consent](ai-agents.md#consent) fields as records rather than proof of legal
  sufficiency, and remember that transcripts and summaries are personal data kept until
  deleted.
- **Model API destinations.** Recorded-call analysis and AI agents both send call data
  outside Odoo: approve the model endpoints before enabling them
  ([Recorded-call analysis](security.md#recorded-call-analysis),
  [Relay and language model](configuration.md#relay-and-language-model)).
- **Relay exposure.** Terminate TLS in front of the relay, expose its WebSocket port
  behind that proxy, disable access logging for the relay's `/ws/` location (its query
  carries the per-call secret), and keep `RELAY_ODOO_URL` on `https` or a private
  network ([TLS and the reverse proxy](installation.md#tls-and-the-reverse-proxy)).

## Pre-launch checks

Follow [Configuration](configuration.md) in its numbered order first, then run these
checks in order.

1. **Packages and modules.** Match [What you need](installation.md#what-you-need) for
   Odoo, Python packages and standard modules. Install `voiceml_connector`, plus
   `voiceml_crm` if CRM linking is wanted and `voiceml_twilio_phone` for a browser phone
   on a Twilio company ([Install the modules](installation.md#install-the-modules)).
2. **Base URL and database selection.** Set `web.base.url` to the public `https://`
   address and `web.base.url.freeze` to `True`, behind a TLS proxy with
   `proxy_mode = True` that passes path and query string unchanged
   ([Make Odoo reachable](installation.md#make-odoo-reachable)). Serve one database or
   set `dbfilter` to select it. Run
   `curl -i -X POST https://<your-odoo>/voiceml/webhook/number`: an empty `403` is
   correct; `404` means another database answered or lacks the module
   ([Getting started](getting-started.md#2-make-odoo-reachable),
   [A webhook answers 404](troubleshooting.md#a-webhook-answers-404)).
3. **Account and sync.** Under **Settings › VoiceML › Account**, choose **Voice
   Provider**, enter **Account SID** and **API Key** (on Twilio the Auth Token, not an
   API key secret), and save ([Account](configuration.md#1-account)). Press **Get
   Balance** and confirm a balance is stored, then press **Sync Account** and confirm
   numbers appear under **VoiceML › Configuration › Numbers**
   ([Sync the account](configuration.md#2-sync-the-account)).
4. **Routing and users.** Give each number at most one destination: saving one pushes
   the voice, status and SMS URLs, rolling back if the push fails
   ([What is pushed to the provider](configuration.md#what-is-pushed-to-the-provider)).
   Set a default caller ID with **Make Default**
   ([Getting started](getting-started.md#5-choose-a-caller-id)) and each called user's
   **VoiceML Phone** or **Ring Browser Phone** ([Users](configuration.md#3-users)). Give
   phone users the VoiceML **User** group
   ([Who can configure what](configuration.md#who-can-configure-what)).
5. **Browser phone** (if used). Complete
   [Setting it up, in order](configuration.md#setting-it-up-in-order): a signing key
   created on the account (**Signing Key SID** and **Signing Key Secret**, not the REST
   API key), **Browser Phone** on, **Route Browser Calls to Odoo** pressed with **TwiML
   App SID** filled, and **Ring Browser Phone** ticked per company. Each user reloads,
   sees **Ready**, and passes **Check calls** under **Call check**.
6. **Relay** (if AI agents are used). Mint `RELAY_ODOO_API_KEY` for the relay's
   technical user and serve the relay behind a TLS proxy preserving `Host` at the root
   of its host name
   ([Mint the relay's API key](installation.md#mint-the-relays-api-key),
   [TLS and the reverse proxy](installation.md#tls-and-the-reverse-proxy)). Set **Relay
   URL**, **LLM Base URL**, **LLM Model** and **LLM API Key** under **Settings › VoiceML
   › AI Voice Agent**
   ([Relay and language model](configuration.md#relay-and-language-model)). Follow
   [Check the deployment](installation.md#check-the-deployment):
   `curl -i https://<relay-host>/health` answers `200` with body `ok` and
   `curl -i https://<relay-host>/ws/1` answers `403` from the relay itself before Odoo
   is asked. Neither uses `RELAY_ODOO_API_KEY`: place a test call to an AI agent and
   confirm `session_started` and `session_finished` in the relay log, with no
   `verify_unavailable` at `status` `401` or `403`.
7. **Test calls and texts.** Call a number from outside (press `1` at screening) and
   place an outbound call; both must reach a final status and duration in **VoiceML ›
   Calls** ([Call it](getting-started.md#8-call-it)). If SMS is used, switch on **Send
   SMS via the Voice Provider**, set **Default SMS Number**, and confirm a two-way text
   and receipt ([Enabling](sms.md#enabling),
   [Delivery receipts](sms.md#delivery-receipts)).

## Backup and copies

Back up **both PostgreSQL and Odoo's filestore**: the filestore holds recordings, MMS
attachments and other binary content that a SQL dump does not contain. Both contain
customer data and provider credentials, so encrypt them in transit and at rest, restrict
access and store copies off the host. Before each upgrade, prove a matched restore per
[Back up PostgreSQL and the filestore](upgrading.md#2-back-up-postgresql-and-the-filestore)
and [Prove that the backup restores](upgrading.md#3-prove-that-the-backup-restores) in
[Upgrading](upgrading.md).

A production copy can act on the live account until neutralised. Neutralise every copy
**before it starts** with `odoo neutralize -d <database>`; the procedure and the use of
a test account are in [Copies of the database](installation.md#copies-of-the-database).
Restore scratch copies on an isolated host with no provider, mail or public-webhook
access, keep provider DNS and `dbfilter` pointed at production so webhooks never hit a
copy ([A webhook answers 404](troubleshooting.md#a-webhook-answers-404)), and enter only
a test account's credentials in a copy that must call a provider.

Neutralisation runs `voiceml_connector/data/neutralize.sql`, which sets
`voiceml_api_key`, `voiceml_signing_key_secret` and `voiceml_llm_key` to `NULL`,
`voiceml_phone_enabled`, `voiceml_analyze_calls` and `voiceml_fetch_prices` to `false`
and `voiceml_sip_sync` to `'off'` on every company:

- **No live provider action.** Odoo's REST client refuses every provider call before it
  is made with "Set the Account SID and API key first." A job that still fires logs that
  error rather than changing provider state.
- **No accepted webhooks.** Signatures use the company API key, so no webhook signature
  verifies ([Webhook authentication](security.md#webhook-authentication)).
- **No browser sign-in or audio upload.** Without the signing secret no browser
  registers, and with `voiceml_analyze_calls` off the analysis job selects no calls.

## Monitoring and alerts

Use the sources in [Where to look](troubleshooting.md#where-to-look): the provider's
request log, Odoo's server log, the relay's standard error, **VoiceML › Calls**,
**Settings › Technical › Scheduled Actions** and the browser's developer console.

- **Odoo logs.** Watch warnings and tracebacks from `odoo.addons.voiceml_connector`.
  Recording download, price fetch, receipt reconciliation and analysis jobs catch
  failures per company or record and log them rather than aborting the run, so a recent
  cron run in **Scheduled Actions** alone does not prove success. App failures log "App
  _id_ failed"
  ([A caller is hung up on by an app](troubleshooting.md#a-caller-is-hung-up-on-by-an-app)).
- **Webhook statuses.** `403` is a signature check failure (base URL, proxy rewriting,
  API key or `AccountSid`; empty body); `404` means another database or one without the
  module received the request; `503` means a conflicting request or temporary media
  download failure and the provider retries; `405` means a non-`POST` request
  ([Every webhook answers 403](troubleshooting.md#every-webhook-answers-403),
  [A webhook answers 404](troubleshooting.md#a-webhook-answers-404),
  [A webhook answers 503](troubleshooting.md#a-webhook-answers-503),
  [A webhook answers 405](troubleshooting.md#a-webhook-answers-405)).
- **Scheduled jobs.** Check **Settings › Technical › Scheduled Actions** for last run
  times and active flags against the eight jobs in
  [Scheduled jobs](architecture.md#scheduled-jobs). Price fetch, analysis and SIP load
  act only where their setting is on. Match failures to symptoms: recordings
  ([A recording never appears on the call](troubleshooting.md#a-recording-never-appears-on-the-call)),
  prices ([Prices and balance](troubleshooting.md#prices-and-balance)), analysis
  ([Transcript and summary of a recorded call](user-guide.md#transcript-and-summary-of-a-recorded-call))
  and SIP ([SIP](sip.md#how-it-stays-in-step-with-the-provider)).
- **Calls and messages.** In **VoiceML › Calls**
  ([See your calls](user-guide.md#see-your-calls)), watch for "Failed" calls, agent
  outcome `error` ([Data model](data-model.md#voicemlcall-the-call-log)), **Listen**
  shown for an unstored recording, analysis in **Failed** state
  ([Transcript and summary](user-guide.md#transcript-and-summary-of-a-recorded-call)),
  and calls stuck "Queued" other than click-to-call calls, which stay Queued until they
  end
  ([Calls are not logged, or stay "Queued"](troubleshooting.md#calls-are-not-logged-or-stay-queued)).
  For SMS, watch delivery states and failure reasons
  ([Delivery receipts](sms.md#delivery-receipts)) and messages whose status never leaves
  "Pending"
  ([Status never changes from Pending](troubleshooting.md#status-never-changes-from-pending)).
- **Relay health and capacity.** Probe `GET /health` for `200` and body `ok`; the
  image's `HEALTHCHECK` checks `/health` on `RELAY_BIND`
  ([Endpoints](relay.md#endpoints),
  [Deploy the relay](installation.md#deploy-the-relay)). On `/ws/<id>`, `403` is a
  refused signature, `429` means signature checks exceeded the rate limit, and `503`
  means Odoo could not be reached, timed out or errored, the session cap was reached, or
  too many signature checks were waiting ([Handshake check](relay.md#handshake-check),
  [Check the deployment](installation.md#check-the-deployment)). Apply proxy rate limits
  too
  ([Edge limits for WebSocket upgrades](relay.md#edge-limits-for-websocket-upgrades)).
- **Relay logs.** Watch the JSON lines on standard error ([Logging](relay.md#logging))
  for `verify_unavailable` (at `status` `401` or `403` on a signed handshake, Odoo
  refused `RELAY_ODOO_API_KEY`), `finish_failed`, `model_error`, `session_failed`,
  `handshake_throttled` and `tool_refused`, alongside `session_started` and
  `session_finished` volume. Monitor HTTP `429` and `503` at the edge because handshakes
  refused by the relay itself for bad headers, wrong path or full capacity are not
  logged. Prompts, transcripts and keys are never logged.

## Week-one checklist

- [ ] Review **VoiceML › Calls** ([See your calls](user-guide.md#see-your-calls)) for
      unexpected failures, missing recordings or **Listen** markers, and check the
      provider's console for non-`2xx` webhook answers
      ([Troubleshooting](troubleshooting.md)).
- [ ] Send and receive texts on SMS-enabled numbers and confirm receipts arrive
      ([Delivery receipts](sms.md#delivery-receipts),
      [Status never changes from Pending](troubleshooting.md#status-never-changes-from-pending)).
- [ ] Have browser phone users check **Ready**, audio devices and **Check calls**, and
      test hold, transfer and parking
      ([Audio devices and phone checks](user-guide.md#audio-devices-and-phone-checks),
      [Parking a call](user-guide.md#parking-a-call)).
- [ ] Check business-hours, queue timeout and parking behaviour on live traffic against
      [Business hours](configuration.md#business-hours),
      [Inbound queues](user-guide.md#inbound-queues) and the bounds in
      [Known limitations](limitations.md) and its
      [numbers table](limitations.md#the-numbers).
- [ ] Re-check **Record Browser Calls** ([Recording](configuration.md#recording)),
      **Transcribe and Summarize Recorded Calls**
      ([Recorded-call analysis](configuration.md#11-recorded-call-analysis)) and, if
      agents run, **Welcome Greeting**, **Record Calls** and consent records
      ([Agents](configuration.md#agents),
      [Recording agent calls](ai-agents.md#recording-agent-calls),
      [Consent](ai-agents.md#consent)) against the law where callers are.
- [ ] Review relay logs and edge codes for `verify_unavailable`, `handshake_throttled`,
      `model_error` or `finish_failed` and for `429` or `503` answers on `/ws/`
      ([Logging](relay.md#logging), [Handshake check](relay.md#handshake-check)).
- [ ] Confirm the VoiceML jobs ran on time and Odoo's log shows no repeated connector
      warnings or webhook `403` failures
      ([Scheduled jobs](architecture.md#scheduled-jobs),
      [Every webhook answers 403](troubleshooting.md#every-webhook-answers-403)).
- [ ] Restore a fresh backup on an isolated scratch host, neutralise it before network
      access, and confirm provider calls and webhooks are refused
      ([Prove that the backup restores](upgrading.md#3-prove-that-the-backup-restores),
      [Copies of the database](installation.md#copies-of-the-database)).

## Where to go next

- [Configuration](configuration.md) — numbered settings and browser phone setup.
- [User guide](user-guide.md) and [SMS](sms.md) — daily use for staff and support.
- [AI voice agents](ai-agents.md) — agent tools, transfers and failure behaviour.
- [Upgrading](upgrading.md) — upgrade runbook and release notes.

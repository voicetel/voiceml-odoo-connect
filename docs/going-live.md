# Going live

A practical page for administrators preparing a production deployment. Each section
links to the canonical page for detail rather than duplicating it.

## Decisions to make before going live

These are security and compliance decisions only you can make. The full list, with the
reasoning behind each, is in [Things to decide before going live](security.md#things-to-decide-before-going-live).
The short version:

- **Database copies.** A copy holds the provider's API key, the browser phone's signing
  key and the language model's key. Started as it is, the copy acts on the real account.
  Neutralize every copy before it starts — see [Backup and copies](#backup-and-copies)
  below.
- **Caller ID is not identity.** The AI agent finds the caller's contact from the
  calling number, which can be forged. Decide where a wrong match can do harm.
- **Admin-authored code.** Python and method apps run code an administrator wrote,
  inside a call. Only VoiceML administrators can create apps.
- **Outbound destinations.** Click-to-call and the browser phone dial any valid number.
  Restrict international or premium destinations in the provider's console.
- **Recordings and the model API.** Recorded-call analysis uploads call audio and
  transcripts to the configured model API. Decide whether that is acceptable.
- **The browser phone's signing key.** Whoever has its secret can sign access tokens
  for the account. Use a signing key created for this Odoo.
- **Recording and AI disclosure.** The greeting check and the consent fields support
  your compliance process; they do not replace it. Check the consent rules where you
  and your callers are before enabling recording.
- **The relay's network position.** Expose only the relay's WebSocket port, behind TLS.

## Pre-launch checks

Work through these in order. Each links to the page that explains the step.

1. **Installation.** Odoo 19.0 Community with the `voiceml` Python package (0.9.9 or
   later), the modules installed, and `web.base.url` set to the public `https://`
   address and frozen. See [Installation](installation.md).
2. **Provider account.** Account SID and API key entered under **Settings › VoiceML**,
   then **Sync Account** pulls numbers, caller IDs and apps. See
   [Configuration](configuration.md#1-account).
3. **Webhook reachability.** Every webhook validates `X-Twilio-Signature` against
   `web.base.url`. If every webhook answers `403`, the base URL does not match what the
   provider calls. See [Troubleshooting](troubleshooting.md).
4. **Numbers routed.** Each number has exactly one destination, and saving pushes the
   voice, status and SMS URLs to the provider. See
   [Configuration](configuration.md#4-numbers).
5. **Browser phone** (if used). A signing key and TwiML App of the account, **Route
   Browser Calls to Odoo** pressed, and **Ring Browser Phone** on each user who should
   be rung in the browser. On a Twilio company, install `voiceml_twilio_phone` too. See
   [Browser phone](browser-phone.md).
6. **Relay** (if AI agents are used). Deployed on a public `wss://` URL behind a
   TLS-terminating proxy that preserves the `Host` header and the path. See
   [The relay service](relay.md) and [Installation](installation.md#deploy-the-relay).
7. **A test call.** Place one inbound and one outbound call and confirm both appear in
   **VoiceML › Calls** with the right status and duration.

## Backup and copies

Back up **both PostgreSQL and Odoo's filestore** before every upgrade, and prove that
the backup restores: a migration cannot be undone by putting the old code back. See
[Upgrading](installation.md#upgrading).

A copy of a production database holds the provider's API key, the browser phone's
signing key and the language model's key. Started as it is, the copy acts on the real
account: it can send texts and place calls, saving a number's destination points that
number's webhooks at the copy, and a change under **SIP** is made at the provider.

Neutralize every copy before it starts: run `odoo neutralize -d <database>`. The
connector's `data/neutralize.sql` clears `voiceml_api_key`, `voiceml_signing_key_secret`
and `voiceml_llm_key` on every company, and switches off `voiceml_phone_enabled`,
`voiceml_analyze_calls`, `voiceml_fetch_prices` and `voiceml_sip_sync`. Every request to
the provider is then refused with "Set the VoiceML Account SID and API key first.", no
webhook signature verifies, and no browser registers. To try the copy against a
provider, enter the credentials of a test account. See
[Copies of the database](installation.md#copies-of-the-database).

## Monitoring and alerts

What to watch, and where the facts are documented:

- **Relay liveness.** `GET /health` answers `200` with body `ok`. The Docker image
  carries a `HEALTHCHECK` against it. See [Endpoints](relay.md#endpoints).
- **Relay capacity.** The relay answers `503` when live calls plus verified upgrades
  reach `RELAY_MAX_SESSIONS` (default 100), and `429` when a source exceeds the
  handshake rate limit. A `503` on `/ws/<id>` that is not a capacity issue means the
  relay cannot reach Odoo. See [Handshake check](relay.md#handshake-check).
- **Scheduled jobs.** Eight cron jobs keep the system in step: recordings download
  (hourly), call prices (every 5 minutes), SIP configuration load (hourly), SMS
  delivery receipts (every 10 minutes), recorded-call analysis (every 5 minutes),
  conference cleanup (every minute), queue timeout redirects (every minute), and
  expired MMS media cleanup (hourly). If recordings or SMS receipts stop arriving,
  check that the jobs are running. See
  [Scheduled jobs](architecture.md#scheduled-jobs).
- **Webhook failures.** A webhook that answers `403` is a signature mismatch (base URL,
  proxy rewriting, or wrong key); `404` means the module is not installed in the
  database that received the request; `503` asks the provider to retry. See
  [Troubleshooting](troubleshooting.md).
- **SMS stuck Pending.** Check **Send SMS via VoiceML**, the default SMS number, and
  whether status callbacks reach Odoo. The receipt job picks up missed receipts every
  10 minutes. See [Troubleshooting](troubleshooting.md).
- **Odoo logs.** The connector logs through Odoo's standard logging. The hosted CI runs
  an OCA log check that fails on any unignored `WARNING`, so production logs should be
  watched for the same.

## Week-one checklist

- [ ] Place and receive test calls on every routed number; confirm call log entries.
- [ ] Send and receive a text; confirm the delivery receipt updates the message state.
- [ ] If the browser phone is used: register from each user's browser, place a call,
      answer an inbound call, try hold and transfer.
- [ ] If AI agents are used: call the agent's number, confirm the greeting discloses
      the AI, exercise one tool, confirm the transcript and summary are stored.
- [ ] If SIP is used: confirm extensions register, a preferred extension rings, and a
      call from a registered extension is logged.
- [ ] Trigger a recording and confirm it downloads into an attachment on the call.
- [ ] Restart Odoo and the relay; confirm scheduled jobs resume and the relay health
      check passes.
- [ ] Restore the backup to a scratch database, neutralize it, and confirm it refuses
      provider requests.
- [ ] Review **VoiceML › Calls** for any call with an unexpected status or missing
      recording.
- [ ] Confirm no `403` or `503` responses appear in the web server's access log for
      `/voiceml/webhook/*` paths.

## Where to go next

- [Installation and deployment](installation.md) — install, deploy the relay, upgrade.
- [Configuration](configuration.md) — account, users, numbers, browser phone, agents.
- [Security model](security.md) — who can do what, and the decisions listed above.
- [Troubleshooting](troubleshooting.md) — symptom-by-symptom fixes.
- [Known limitations](limitations.md) — what the software does not do.

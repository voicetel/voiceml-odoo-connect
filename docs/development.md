# Development

For the developer changing the connector or the relay. Before:
[Architecture](architecture.md) and [Installation](installation.md). Next:
[Call routing](call-routing.md).

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Repository layout

```
.
├── voiceml_connector/      the Odoo module
├── voiceml_crm/            optional Odoo add-on: calls on leads and opportunities
├── voiceml_twilio_phone/   optional Odoo add-on: Twilio's Voice JavaScript SDK for the browser phone
├── voiceml_relay/          the relay service (a separate Python package)
├── docker/odoo/            Odoo 20.0 image with the voiceml package
├── docker/odoo-test/       the same, plus Chrome for browser tests
├── compose.yaml            PostgreSQL + Odoo + relay for local development
├── requirements.txt        Python dependencies, generated from the manifests
├── docs/                   this documentation
├── .pre-commit-config.yaml lint and formatting for every component
└── .github/workflows/      pre-commit, Odoo test, relay test, production images, browser
                            SDK checks, translation templates and stale-issue workflows
```

`voiceml_crm` is small: two model files (`crm_lead.py`, `voiceml_call.py`), two views
and three test files. It depends on `crm` and `voiceml_connector` and extends
`voiceml.call` through the hooks the connector leaves for it (`_voiceml_browser_origin`,
`_voiceml_post_summary`, `_voiceml_click_to_call(number, record=…)`).

The tooling comes from the OCA addons repository template (Odoo 20.0, ruff). The relay
shares the ruff configuration and is excluded from the Odoo-only pylint hooks.

## The browser phone's SDKs

The browser phone runs the provider's own RTC SDK. Both are third-party files, shipped
unmodified, and excluded from formatting and linting (pre-commit skips `static/lib/`):

```
voiceml_connector/static/lib/voiceml-rtc/
├── voiceml-rtc.min.js      the VoiceML RTC SDK browser bundle (sip.js inside)
├── VERSION                 the bundled npm release
└── LICENSE                 MIT with the Commons Clause restriction, VoiceTel
voiceml_twilio_phone/static/lib/twilio-voice/
├── twilio.min.js           Twilio's Voice JavaScript SDK
├── sounds/                 Twilio's call and DTMF MP3s, served locally
├── VERSION                 the bundled npm release
└── LICENSE.md
```

The sip.js MIT notice is in the header of `voiceml-rtc.min.js`. Neither file is in an
asset bundle: `static/src/webphone/sdk.esm.js` in the connector, and
`static/src/sdk.esm.js` in the add-on, load it on demand when the phone registers, and
register the loader under the provider's name (`voiceml`, `twilio`). The provider name
is the only thing that decides which SDK a company's phone loads.

Before releasing either bundle, sync it from the npm `latest` tag. The provider argument
is required in these examples because the script defaults to `voiceml`; from the
repository root:

```bash
bash scripts/update-voiceml-rtc.sh --check voiceml
bash scripts/update-voiceml-rtc.sh --check twilio
bash scripts/update-voiceml-rtc.sh --update voiceml
bash scripts/update-voiceml-rtc.sh --update twilio
bash scripts/update-voiceml-rtc.sh --verify voiceml
bash scripts/update-voiceml-rtc.sh --verify twilio
```

`--check` compares the bundled `VERSION` with npm `latest` and fails when they differ.
`--update` vendors the latest tarball and rewrites the loader pin. `--verify` checks the
pinned files against npm at the bundled version, whether or not that is `latest`.

The script verifies the tarball against npm's SHA-512 integrity value, copies the
browser bundle and license byte for byte, and records the version in `VERSION`. It also
writes the version to `SDK_VERSION` in the provider's loader
(`voiceml_connector/static/src/webphone/sdk.esm.js`,
`voiceml_twilio_phone/static/src/sdk.esm.js`), which puts it in the bundle's URL so that
browsers fetch the new bundle after an upgrade; `--check` and `--verify` fail when the
two differ. The **VoiceML RTC SDK** workflow runs the updater's offline tests and
verifies the pinned files of both SDKs (`--verify voiceml`, `--verify twilio`) against
npm on pull requests and pushes to `20.0`. The **Browser SDK freshness** workflow
compares both with npm `latest` daily (`--check`), without changing the files, on both
maintained branches. Review the upstream release notes and run the browser tests before
releasing: one of them checks that the bundle provides the `Device` and methods the
phone uses.

Inside each SDK directory, the updater manages only the browser bundle, license and
`VERSION` file (and the loader pin above). It does not manage the Twilio call and DTMF
sounds under `twilio-voice/sounds/`: those are served locally, and the browser tests
check that every `Device.SoundName` has a local file. If a Twilio SDK update adds a
sound, add the corresponding file and mapping before releasing; otherwise the SDK falls
back to its CDN.

### SDK features the panel does not use

The panel uses the part of the VoiceML RTC SDK 0.10.6 that fits a phone in an Odoo page.
What it leaves out, and why:

| SDK feature                                                                                                                     | Instead, or why not                                                                                                                                                                                                  |
| ------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Text messages: `device.messages`                                                                                                | Texts go through the provider's REST API and Odoo's webhook, which log them in Odoo. See [Messages](browser-phone.md#messages)                                                                                       |
| `consult()`, `cancelConsult()`, `completeConsultTransfer()`, `startThreeWay()`                                                  | Odoo moves the other party's leg through the REST API, which keeps the call log and the user's rights. See [Attended transfer](browser-phone.md#attended-transfer) and [Conferencing](browser-phone.md#conferencing) |
| `handoffCall()`, `connectToken`, `handoffMedia()`                                                                               | Another tab takes a call over through the hold queue. See [Taking a call to another tab](browser-phone.md#taking-a-call-to-another-tab)                                                                              |
| Screen sharing and meeting handoff: `device.meeting`                                                                            | The SDK reports both as unsupported                                                                                                                                                                                  |
| Choice of camera: `device.meeting.selectCamera()`                                                                               | The browser's own setting decides. See [Video calls](browser-phone.md#video-calls)                                                                                                                                   |
| Meeting rooms: `Meeting`, `MeetingSession`, `MeetingRecorder`                                                                   | A separate client with its own service and token. The panel places calls; conferences go through the provider's REST API. See [Conferencing](browser-phone.md#conferencing)                                          |
| Busy lamps, voicemail waiting and presence: `device.blf`, `device.voicemail`, `device.presence`                                 | Odoo knows its users' calls and status, and keeps the voicemails itself                                                                                                                                              |
| Push: `handlePushNotification()`, `declinePushCall()`, `incomingPush`                                                           | For mobile and desktop apps. The browser phone rings in an open Odoo page                                                                                                                                            |
| Custom transports, credential resolvers and WebRTC overrides                                                                    | The built-in SIP transport and access tokens are used. Only the tests replace the transport                                                                                                                          |
| Audio processors: `device.audio.addProcessor()`                                                                                 | The panel does not change the sound                                                                                                                                                                                  |
| Low-level WebRTC and network options: `rtcConfiguration`, `iceServers`, `codecPreferences`, `maxAverageBitrate`, `dscp`, `edge` | The SDK's defaults apply. No TURN server can be set in Odoo; see [Network](browser-phone.md#network)                                                                                                                 |
| `sample` and `volume` events                                                                                                    | The panel shows the SDK's quality warnings only, and keeps no measurements. See [Call quality](browser-phone.md#call-quality)                                                                                        |

The [contract tests](development.md) check the features that are used against the
bundled SDK. Review this list when the bundle is updated.

### Sources

- [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk), README and CHANGELOG
  up to version 0.10.6: the `Device` and `Call` API, `call.hold()`, the access token,
  the signalling domain and `wss://<domain>:8443`, network and TURN, error codes.
- Twilio: [The `<Conference>` noun](https://www.twilio.com/docs/voice/twiml/conference),
  its status callback events and participant labels, and the
  [Conference Participant resource](https://www.twilio.com/docs/voice/api/conference-participant-resource).
- Twilio: [Voice JavaScript SDK](https://www.twilio.com/docs/voice/sdks/javascript),
  [`Twilio.Device`](https://www.twilio.com/docs/voice/sdks/javascript/twiliodevice),
  [`Twilio.Call`](https://www.twilio.com/docs/voice/sdks/javascript/twiliocall) and
  [Access tokens](https://www.twilio.com/docs/iam/access-tokens).
- TwiML [`<Dial>`](https://www.twilio.com/docs/voice/twiml/dial),
  [`<Number>`](https://www.twilio.com/docs/voice/twiml/number),
  [`<Client>`](https://www.twilio.com/docs/voice/twiml/client),
  [`<Conference>`](https://www.twilio.com/docs/voice/twiml/conference),
  [`<Enqueue>`](https://www.twilio.com/docs/voice/twiml/enqueue) and
  [`<Queue>`](https://www.twilio.com/docs/voice/twiml/queue).
- [Modify calls in progress](https://www.twilio.com/docs/voice/tutorials/how-to-modify-calls-in-progress).

## Conventions

- **Formatting** is whatever `ruff format` and `prettier` produce. Do not hand-format.
- **No new suppressions.** Fix what a linter reports. The few existing `# noqa: BLE001`
  exceptions cover deliberately broad exception handling; do not copy them casually.
- **Odoo module**: OCA guidelines. User-facing strings go through `self.env._`.
- **Relay**: typed, checked with `mypy --strict`.
- **Markup** is built only with `tools/markup.py`. Never concatenate XML.
- **Provider differences** go in the provider profile, not in an `if` in a call path.
- **Every outbound HTTP request has a timeout.**
- **No `cr.commit()`** in module code.
- **Tests never touch the network.**
- **Commit messages** use a short imperative summary with a component scope, as the
  repository's history does: `Relay: handle out-of-order reconnect setup answers`,
  `Docs: explain the upgrade runbook`. Keep the summary under 50 characters and body
  lines under 80.

## Checks

Run all three before proposing a change.

### 1. pre-commit

```bash
pre-commit run --all-files
```

pre-commit only looks at files git knows about. Add new files first (`git add -N <file>`
is enough), or they are silently skipped.

### 2. Running the Odoo tests

The suite needs Odoo 20.0 with the `crm` module, PostgreSQL, the `voiceml` package and,
for the browser tests, Chrome and `websocket-client`. The two Dockerfiles provide all of
it:

```bash
docker network create vml-test
docker run -d --name vml-db --network vml-test \
  -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres postgres:16

docker build -t voiceml-odoo:test docker/odoo
docker build -t voiceml-odoo:chrome docker/odoo-test

# VoiceML profile, on its own test database
docker exec vml-db dropdb -U odoo --if-exists test_voiceml
docker run --rm --network vml-test \
  -e HOST=vml-db -e USER=odoo -e PASSWORD=odoo \
  -e VOICEML_TEST_PROVIDER=voiceml \
  -v "$PWD":/mnt/extra-addons:ro voiceml-odoo:chrome \
  odoo -d test_voiceml -i voiceml_connector,voiceml_crm,voiceml_twilio_phone \
       --test-enable \
       --test-tags /voiceml_connector,/voiceml_crm,/voiceml_twilio_phone \
       --stop-after-init

# Twilio profile, on a separate test database
docker exec vml-db dropdb -U odoo --if-exists test_twilio
docker run --rm --network vml-test \
  -e HOST=vml-db -e USER=odoo -e PASSWORD=odoo \
  -e VOICEML_TEST_PROVIDER=twilio \
  -v "$PWD":/mnt/extra-addons:ro voiceml-odoo:chrome \
  odoo -d test_twilio -i voiceml_connector,voiceml_crm,voiceml_twilio_phone \
       --test-enable \
       --test-tags /voiceml_connector,/voiceml_crm,/voiceml_twilio_phone \
       --stop-after-init
```

Each command selects its provider profile explicitly with `-e VOICEML_TEST_PROVIDER`
(`voiceml` on `test_voiceml`, `twilio` on `test_twilio`), so a shell
`VOICEML_TEST_PROVIDER` variable cannot override the container's explicit `-e` setting.
Each profile uses its own database on `vml-db`, dropped and recreated by name with
`dropdb --if-exists` before the run so profiles never share database state and re-runs
start clean. Each run prints its own totals, and they grow with almost every change:
Odoo ends with `0 failed, 0 error(s) of N tests` for the profile, and the browser steps
print Hoot's `Passed N tests` for the connector and for `voiceml_twilio_phone`. On
2026-12-22 that was 356 Odoo tests and 210 browser tests under each profile.

The Odoo test containers use `--rm` and remove themselves on exit. Once you no longer
need the test databases on `vml-db` (including for translation export below), drop the
two named test databases and remove the temporary database container and network:

```bash
docker exec vml-db dropdb -U odoo --if-exists test_voiceml
docker exec vml-db dropdb -U odoo --if-exists test_twilio
docker rm -f vml-db
docker network rm vml-test
```

Continuous integration does the same. The `tests` workflow runs the suite on Odoo and on
OCB under the VoiceML profile, and a third matrix entry sets
`VOICEML_TEST_PROVIDER=twilio` to run it on Odoo under the Twilio profile. A fourth runs
it under the Twilio profile with Odoo's `sms_twilio` installed beside the add-ons, and
fails if that module did not install. The OCB entry installs the oldest `voiceml`
package the connector declares (`requirements.txt`, from the manifest); the others take
the latest. Raise the minimum in the manifest when the code needs a newer one.

The same workflow builds each add-on as a wheel and compares the files in it with the
files the repository tracks (`scripts/check_addon_packages.py`), so a file that an
installation from the package would lack fails the pull request.

Use Python 3.12 for local development. Odoo runs on its base image's Python:
`docker/odoo/Dockerfile` builds on `odoo:20.0`, which runs Python 3.12 (3.12.3 on the
pinned image), and Odoo CI on `20.0` also runs Python 3.12 from OCA's pinned
`py3.12-odoo20.0` and `py3.12-ocb20.0` images. Python 3.10 (end-of-life 2026-10-01) is
legacy / best-effort: it is not used by Odoo CI or the Odoo image on this branch.

The `production images` workflow also builds the actual Odoo production image and its
derived browser-test image, then runs both provider profiles from that artifact. It
checks production dependency imports, the declared `voiceml` Python package and non-root
execution. A second job builds the relay image and checks its imports, runtime user,
HTTP health endpoint and Docker healthcheck, and validates `docker compose config`.
These gates catch image-only dependency, entrypoint and health-check regressions that
the OCA and hosted-Python jobs cannot see.

To check coexistence with Odoo's Twilio SMS module by hand, install both:
`-i voiceml_connector,sms_twilio`. The `tests` workflow does so in a matrix entry of its
own.

### 3. Relay tests and types

```bash
cd voiceml_relay
pip install -e '.[test]'
pytest --cov --cov-fail-under=95
mypy
```

The `relay` workflow runs these on Python 3.10 and 3.12 and fails below 95% coverage.
Production runs Python 3.12 (`python:3.12-slim` in `voiceml_relay/Dockerfile`), and
Python 3.12 is the recommended version for local development. Python 3.10 (end-of-life
2026-10-01) is legacy / best-effort compatibility: `pyproject.toml` still allows
`>=3.10`, but 3.10 is not a production target. The workflow is triggered by changes
under `voiceml_relay/`, to the workflow file, and to
`voiceml_connector/tools/jsonschema.py`, because the relay's copy of the schema subset
must stay equal to the connector's.

Keep both Python versions passing before proposing a relay change: CI gates on
`test (3.12)` and `test (3.10)`. The two versions resolve different major versions of
`websockets` (17 on Python 3.12, 16 on legacy Python 3.10), which is why 3.10 stays in
CI even though it is legacy. The order in which the two ends of a loopback connection
resume differs between `websockets` versions, so a test that depends on the session
still running when the client acts can pass on one and fail on the other. Give a
scenario its own model script and switch Odoo off while the session is idle.

## How the tests are built

No automated test calls a provider: provider APIs are mocked and webhook payloads are
signed locally, and the only sockets are loopback servers for the tests.

### Odoo

`tests/common.py` provides the fixtures everything else uses:

- `VoiceMLSetup._voiceml_setup()` sets the company's provider, Account SID and API key
  and an `https` base URL.
- `mock_api(handler)` routes the SDK through an `httpx.MockTransport`; the handler
  receives each request and returns a response.
- Webhook tests sign real HTTP requests with `voiceml.webhooks.compute_signature` and
  post them to the running test server.

| File                     | Covers                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `common.py`              | The fixtures above; not a test file                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `fake_sip.py`            | A stand-in for the provider's SIP and trunking resources, kept in memory; not a test file                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `test_install.py`        | The groups as installed: **Administrator** implies **User**, **User** implies Odoo's internal user, and the two technical groups (webhook and relay) imply nothing but the regular-user marker Odoo 20 gives them                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `test_access.py`         | Who has access to which calls and their recordings (`security/ir.access.csv`): a user reads their own calls, those handed over to them, a colleague's calls with them and their ring groups', and changes none; an administrator reads and deletes the company's; the webhook user reads them and deletes none; an internal user without a VoiceML group has none; another company's calls are out of reach                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `test_profile.py`        | Profile loading and schema failures                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `test_jsonschema.py`     | The schema subset                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `test_markup.py`         | The element builder                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `test_client.py`         | The client factory and error mapping                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `test_company.py`        | Settings constraints, protected endpoint fields, signature check, technical environments                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `test_records.py`        | Numbers, apps, caller IDs, user fields, access rights, records from calls, business hours and holidays                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `test_identifiers.py`    | Identifiers that end in a line break are refused: the Account SID, a number's phone and SID, and a call SID in the call log                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `test_sync.py`           | Sync: idempotence, removal, ignored numbers                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `test_menus.py`          | Menu rendering, destinations, validation, one option per key, company checks                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `test_webhooks.py`       | The routing matrix through signed requests; signature failures                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `test_apps.py`           | Markup, Python and method apps; sandbox escape attempts                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `test_calls.py`          | Status ordering, recordings, prices, click-to-call, the audio route                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `test_phone.py`          | The browser phone: the access token and who gets one, whether the user has a phone of their own, practice offered to every VoiceML user, SID checks, dial tickets (single use, expiry, the client identity), the app, status and dial webhooks, the call logged once, hold, resume, transfer to a number and to a colleague (who can take one, the unanswered transfer, recording after the transfer, who transferred the call), attended transfer (from the hold queue and in the call to a colleague, the room and its recording, a transfer that fails at either move), conferencing (start and host rejoin, REST and browser invitations, participant callbacks and terminal states, removal, host and guest cleanup, recording, invite expiry, capacity and the unjoined-host cron), call parking (the company's slots and their limit, the slot's queue, a taken slot, the slot list and the contact's name, the first pick-up winning, the taker's control and call log, a parked call nobody picks up ringing the user who parked it, a party who hangs up while parked) and hang-up of a held call, control limited to the user's own calls, inbound ringing and its company scope, the panel's recent calls and their outcomes, the Missed mark, calls to a colleague (the checks, the routing and caller ID, the internal call's log, status, voicemail and recent lines on both sides), naming a colleague from a browser identity, Do Not Disturb, a colleague on a call, recording (on demand with several recordings per call, the request and the tone per profile, the status callback and the download, who may read the recordings, a refusal under Off, Always at the dial and on an answered inbound call, a call the number records), Route Browser Calls to Odoo and its status callback, the legacy Twilio address |
| `test_queue.py`          | Inbound queues: enqueue and position, full and no-agent fallback, timeout and abandon, call-specific claim/dequeue RPCs, out-of-order waiters, answered-webhook log assignment without recording, Dial-action no-answer and control redirects, capacity updates, ghost cleanup, evidence-based member-404 retries, late answered callbacks, panel-expiry/provider-Dial ownership, fallback-user controls, and cron fallback                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `test_queue_abandon.py`  | A caller who hangs up while the agent rings: the entry is abandoned, the fallback user is not assigned, and the call log stays correct                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `test_sms.py`            | Sending, Send From, receipts and their reconciliation, inbound threading and deduplication, scoped inbound/outbound MMS, signed provider media URLs, sender capability, queued delivery and early receipts, attachments/access, retry/redirect/byte-limit handling, the browser phone's conversations, unread counts, texts and inline pictures                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `test_sms_security.py`   | Sending against a forged context: another company named in the context or in the allowed companies, in the composer's modes and through direct creation, and forged picture-message media or deferral from the composer and the panel; the legitimate sends still work                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `test_sms_forgery.py`    | Forged SMS records: a user creating or writing the SMS fields of a message or a notification is refused, a forged entry does not show in the panel, and inbound routing is not misled                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `test_sms_status.py`     | SMS status order (a status never goes back) and the reconciliation of ready, processed and pending receipts                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `test_card.py`           | The browser phone's number card (the contact, the history the user may read, related records counted with the user's rights, a shared number, the refusals), a call logged by hand, and call activities (listed, rescheduled, done with the call's summary and a follow-up, the refusals)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `test_spoken.py`         | The company's spoken language: translated built-in prompts, the `language` on every `<Say>`, and the language notices and records use                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `test_sip.py`            | SIP: loading domains, credential lists, IP access lists, mappings, extensions and trunks, changes and deletions at the provider, refusals and half-done changes, the password shown once and kept nowhere, New Extension, who is registered, the schedule and Sync Account, administrators only, companies kept apart                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `test_agents.py`         | Agents, consent, calling window, the relay methods, the JSON-2 route                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `test_store_metadata.py` | The store listing of the three add-ons: the manifest's name, version series, licence, support address, images, data files and assets; the store page's local files, present and served; no style block, outside addresses written out, Python packages named                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `test_js.py`             | Runs the connector's whole Hoot suite in `static/tests/`: `call_button.test.js` (the Call button), `card.test.js` (the number card), `webphone.test.js` (the panel, on a stand-in `Device`), ten panel files on the bundled SDK and `rtc_contract.test.js` (the bundled VoiceML RTC SDK); see [Browser phone tests](#browser-phone-tests)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `test_benchmarks.py`     | Load tests and profiling; excluded from the normal run                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |

`voiceml_crm/tests/` has three files:

| File                   | Covers                                                                                                                                                                          |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `test_crm.py`          | Automatic lead matching, ambiguous and explicit targets, Call via Callback, Create CRM Lead, browser calls linked to a lead, recorded-call analysis and the summary on the lead |
| `test_call_link.py`    | Linking, the chatter note and who can read it, dangling links                                                                                                                   |
| `test_translations.py` | Every message in the module's Python code is in its translation template                                                                                                        |

Markup is always asserted by parsing the XML, never by comparing strings.

`voiceml_twilio_phone/tests/` has one file:

| File         | Covers                                                                                                                                                             |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `test_js.py` | Runs the add-on's one Hoot test (`static/tests/sdk.test.js`): the bundled Twilio SDK is registered for the `twilio` provider and has the `Device` the phone drives |

The add-on's legacy route, `/voiceml/webhook/twilio/app`, is tested in the connector's
`test_phone.py`.

Two rules the hosted jobs enforce:

- A module's browser tests must be listed in its manifest under `web.assets_unit_tests`.
  Without that entry the suite id matches nothing, and the browser test waits out its
  whole timeout.
- Any `WARNING` in the test log that `checklog-odoo.cfg` does not ignore fails the job.
  A test that provokes a warning wraps it in `assertLogs`, and a new model needs an
  access rule, or Odoo warns when it is installed.

### Browser phone tests

Four kinds, and none replaces another:

| Kind                   | Where                                                                                                                                                                | What runs                                                                                                                        |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Panel tests            | `webphone.test.js`                                                                                                                                                   | The panel on a stand-in `Device` and `Call`. Fast, but the stand-in has none of the SDK's own rules                              |
| Panel tests on the SDK | `attachments`, `audio`, `call_check`, `call_messages`, `connectivity`, `hardware`, `lines`, `quality`, `tabs_dial` and `video` (`.test.js`), with `rtc_panel.esm.js` | The panel on the bundled SDK over the offline transport, for what depends on the SDK's own rules                                 |
| SDK contract tests     | `rtc_contract.test.js`, over the offline transport in `rtc_transport.esm.js`                                                                                         | The bundled VoiceML RTC SDK as shipped: its version against `VERSION`, the API the panel uses, call states, errors and two calls |
| Live provider testing  | By hand                                                                                                                                                              | Real registration, signalling and audio                                                                                          |

A feature that uses more of the SDK adds a contract test for it. When the panel depends
on a rule of the SDK (a call on hold still counts as a call, for example), test the
panel over `contractSDK()` rather than teaching the stand-in the same rule.

### What the browser phone's tests cover

Covered by tests under both provider profiles:

- **Sign-in and calling:** the token and its claims, whether the user has a phone of
  their own, practice offered to every VoiceML user, the dial and resume tickets and
  their refusals, every webhook route, the identity check, a call logged once and the
  CRM record written once.
- **Hold and transfer:** hold and resume in the hold queue, a hold that runs out, a
  party who hangs up on hold, transfer of a live and of a held call to a number,
  attended transfer from the hold queue and in the call to a colleague (the room, the
  call log, the room's recording and the colleague's control of the caller), a transfer
  that fails at either move, one nobody answers, a transfer of an inbound call to a
  colleague with its recording, call log and voicemail notice, who can take a transfer,
  hold and resume in the call, and a refused hold change.
- **Ringing and the log:** the browser ringing with the phone and its company scope, the
  recent calls and their outcomes, and the **Missed** mark set by a user's and a ring
  group's dial action.
- **Colleagues:** a call to a colleague (its checks, routing, log, status and recent
  lines on both sides), the colleague named from a browser identity, Do Not Disturb and
  a colleague on a call.
- **Recording:** on demand with several recordings per call, the request sent to the
  provider with the tone only under the VoiceML profile, the status callback and the
  download, who may read the recordings, a refusal under **Off**, **Always** at the dial
  and on an answered inbound call, and a call the number records.
- **Parking:** the company's slots and their limit, the queue the other party is moved
  to, a taken slot, the slot list and who may see the contact's name, the first pick-up
  winning, the taker's control and call log, the chatter notes, a parked call nobody
  picks up ringing the user who parked it, and a party who hangs up while parked.
- **Texts:** a received text tagged and announced to the company's VoiceML users, the
  conversation with the contact's name and its unread count, read for one user only, a
  reply sent to the number and posted on the conversation's record, a text to a new
  number making a contact, and the refusals (an empty or too long text, an invalid
  number, a user without VoiceML access).
- **The number card:** the contact and its email, the history of the calls the user may
  read, a shared number naming nobody, the leads counted being those the user may read,
  a user without VoiceML access, and an invalid number.
- **Calls logged by hand and activities:** logging on the contact or on a new contact
  for an unknown number, and the refusals of a direction, a result or minutes out of
  range; only the user's own activities of the **Call** type, overdue and upcoming, the
  type's name without a summary, the record's number, a reschedule and a refused date,
  done with the call's summary and a follow-up to-do, and the refusal of a to-do or a
  wrong id.

The panel is also covered in a real browser:

- **Search, favourites and the frame:** the contact and colleague search and Enter,
  colleague favourites, the tabs, the recent calls and calling a colleague back, the
  caller card and a colleague's call, Do Not Disturb, keyboard tones, the systray
  hang-up, the ringer, desktop alerts and the call errors.
- **Two lines:** a waiting call declined, ended by its caller and ringing on screen once
  the call on screen ends; hold and answer on VoiceML and on Twilio; hold and dial;
  switching lines and ending either one.
- **Attended transfer:** consulting a number and transferring the call on hold to it,
  hanging up a consultation and the caller coming back off hold, a consultation that
  cannot be placed, and on Twilio a transfer the caller cannot follow and the resume
  from the queue.
- **Parking:** parking a call in a free slot and the browser leaving it, picking one up
  from the **Parked** tab as it follows the server, and no tab or button without slots.
- **Messages:** the **Messages** tab and its unread badges, opening a conversation and
  sending a reply, texting a number typed in the dial field, a new text announced, and
  texting the caller during a call with the conversation staying after it.
- **The number card and activities:** the card opened from the caller card, its history
  and related records, no **Call** during a call, no **Create** without the right,
  logging a call by hand; the activity filters and their counts, **Call** disabled
  without a number, a reschedule, done with the call's summary, and a lead's activity
  calling with the lead as the call's record.
- **Calls from the user's phone:** the choice and its notice kept in the browser, a
  number from the keypad placed by callback with no browser call, the **Call** button
  left to its own callback, a colleague still called from the browser, and no choice for
  a user without a phone of their own.
- **Recording and practice:** the record button (start, stop, the company's recording,
  no button under **Off**); the icon and **Practice** in a company without a browser
  phone, an outgoing practice call answered and held, a transfer that only says what
  would happen, a simulated incoming call answered, leaving practice, practice refused
  during a call, the real device released in a company with a phone, a practice call
  placed without a ticket and the real phone signed in again.
- **The mini phone:** a call shrunk to the corner of the page, its mute and keypad
  tones, back to the panel with the call going on, and a hang-up from it; with a
  stand-in for Document Picture-in-Picture, the 280 × 160 window with the page's styles,
  a button pressed in it, the window closed by the user bringing the panel back, and the
  window closing with the call.
- **Audio and several tabs:** devices chosen and kept for the next sign-in, a browser
  that cannot choose an output, unnamed devices, a refused microphone test, reconnect
  held back during a call and an unplugged device; two panels in one page with a
  stand-in for Web Locks, where only the first registers a device, a **Call** button in
  the second is dialled through the first, a number that cannot be formatted is left to
  the callback, the call's state is shown in the second with mute and hang-up from it,
  **Use this tab** is refused during a call, the first tab's practice is shown in the
  second and its **Call** button is not dialled through it, moving the phone between
  calls releases the first tab's device and ends its practice, and a call ringing in the
  first opens the second panel and is answered from it.

Conferencing is covered by the server regressions and by browser tests for starting and
rejoining with a ticket, a late old-leg event, explicit hang-up cancellation, a failed
rejoin keeping room-level controls, participant refresh and removal, number and
colleague invites, leaving, registration invitations and second-line guards, guest
snapshots and cleanup, and practice refusal.

Video calls are covered by server tests for who may place one, the TwiML and the refused
recording, and by browser tests on the bundled SDK with a stand-in for the wire and the
camera: start after the answer, retry, refusal, a blocked camera, hold, the end of the
call and the called side.

Inbound queues are covered by tests for enqueue and position, timeout, abandon, full and
no-agent fallback, call-specific pickup and retry races, control-before-callback
linking, late callbacks, fallback-user controls, existing call controls, and cron
dequeue to the signed fallback. The mini phone's window has been tested with a stand-in
only, not in a browser's own Picture-in-Picture window, and several tabs have been
tested in one page only, not in real browser tabs.

### Benchmarks

Tagged `benchmark` and `-standard`, so the normal run skips them:

```bash
odoo -d test -i voiceml_connector --test-enable --test-tags +benchmark --stop-after-init
```

They send 1,000 signed requests to each hot route and print requests per second. The
normal suite also pins query counts on the number webhook, the call-status webhook, the
inbound SMS route and the relay's tool method; a change that adds a query to one of
those fails a test.

### Relay

`tests/test_relay.py` starts a real server on a loopback port. `FakeOdoo` and `FakeLLM`
are `httpx.MockTransport` handlers with switches for every failure the relay must
survive (Odoo down, a refused tool, a model error, a slow stream). Each test that uses
the `rig` fixture runs once per provider profile. The suite covers full conversations
with tool calls, interruptions, key presses, transfers, every limit, an Odoo outage, and
malformed and oversized frames. `tests/test_package.py` covers the command-line entry
point, `tests/test_handshake_limits.py` the limits on signature checks,
`tests/test_deadlines.py` the wall-clock limits and `SIGTERM`,
`tests/test_model_limits.py` the limits on the model's output, `tests/test_origin.py`
the check of `RELAY_ODOO_URL`, `tests/test_health.py` the health check,
`tests/test_reconnect_state.py` what a reconnect inherits and the ordering of reconnect
attempts, `tests/test_setup_validation.py` malformed start payloads and agent limits,
`tests/test_prompt_data.py` caller context kept as data rather than instructions, and
`tests/test_image.py` that both images install only hash-locked inputs.
`tests/image_health.sh` runs the image's health check on every supported bind. A normal
run prints pytest's own summary (318 passed, 2 skipped on 2026-12-22) and fails under
95% coverage.

## Extending

### Add a call flow without touching the module

Write an app. A **method** app is the usual choice for anything non-trivial: put a
`voiceml_route_<name>(self, params)` method on a model in your own module, return
elements built with `E`, and select it in an app record. See
[Configuration](configuration.md#6-apps).

### Add an agent tool

A tool has four parts, all in `voiceml_connector`:

1. **The seed record** in `data/voiceml_agent_tools.xml`: `key`, `name` and the
   `description` the model reads.
2. **The schema** in `TOOL_SCHEMAS` (`models/voiceml_agent.py`). Use only the keywords
   `tools/jsonschema.py` supports, and set `additionalProperties: False`.
3. **The handler** `_voiceml_tool_<key>(self, call, args)` in `models/voiceml_relay.py`.
   It receives the call and the validated arguments and returns a JSON-serialisable
   dictionary. Keep it bound to `call`: its contact, its agent's record target, its
   agent's handoff targets.
4. **Tests** for the schema, for a refused call from another company, and for the tool
   being disabled.

If the tool depends on a provider capability, add its key to `GATED_TOOLS` with the
profile flag that controls it.

A tool whose result the model only needs to read requires no relay change. A tool that
must make the relay _do_ something (send a message to the provider, end the session)
returns an `action`, and `Session._tool` in the relay must handle that action.

### Add a webhook

Decorate the handler with `@webhook("/voiceml/webhook/<name>")`. It receives
`(self, env, company, params)` plus any path arguments. Return bytes from
`response(...)` for TwiML, or nothing for `204`. Read input only from `params`, validate
every value, and add the route to the signature tests.

### Add a provider difference

Add a key to both profiles and to the schema file, read it through
`profile.get(env, company.voiceml_provider)`, and run the suite under both profiles.

## The JSON Schema subset

The connector and the relay validate with the same small implementation instead of an
external package; the relay's copy accepts exactly the connector's subset. Supported
keywords: `$schema`, `type`, `enum`, `const`, `required`, `properties`,
`additionalProperties` (boolean), `items`, `minLength`, `maxLength`, `pattern`,
`minimum`, `maximum`, `maxItems`, `oneOf`, plus the annotations `title` and
`description`. A schema using any other keyword is refused, so a rule cannot be dropped
silently.

## Translations

The templates are `voiceml_connector/i18n/voiceml_connector.pot` and
`voiceml_crm/i18n/voiceml_crm.pot`. Regenerate them after changing strings, against a
database that has both modules installed. A test of `voiceml_crm` fails when a message
in its Python code is missing from its template. `odoo i18n export` reads the database
host, user and password from a configuration file given with `-c` (not from `HOST`,
`USER` or `PASSWORD` environment variables) and finds the modules through that file's
`addons_path`, which must cover both Odoo's own addons directory and this repository:

```bash
cat > /tmp/odoo-i18n.conf <<'EOF'
[options]
db_host = 127.0.0.1
db_port = 5432
db_user = odoo
db_password = odoo
addons_path = /usr/lib/python3/dist-packages/odoo/addons,/path/to/voiceml-odoo-connect
EOF
chmod 600 /tmp/odoo-i18n.conf

odoo i18n export -c /tmp/odoo-i18n.conf -d test -o /tmp/voiceml_connector.pot voiceml_connector
odoo i18n export -c /tmp/odoo-i18n.conf -d test -o /tmp/voiceml_crm.pot voiceml_crm
```

With the Docker stack from step 2 (`vml-test` network, `vml-db` database host,
`voiceml-odoo:chrome` image, `test_voiceml` database with both modules installed, before
the cleanup commands above), bypass the image's `/entrypoint.sh` with
`--entrypoint odoo` and pass `-c` on the subcommand. (`/entrypoint.sh` otherwise appends
`--db_host` and similar flags after the arguments, which the `i18n` subcommand rejects.)
Write `-o -` to standard output and redirect on the host, since a file written inside
the container is removed with `--rm` (`--user root` lets the process read the
`chmod 600` file):

```bash
cat > /tmp/odoo-i18n-docker.conf <<'EOF'
[options]
db_host = vml-db
db_port = 5432
db_user = odoo
db_password = odoo
addons_path = /usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons
EOF
chmod 600 /tmp/odoo-i18n-docker.conf

docker run --rm --user root --entrypoint odoo --network vml-test \
  -v "$PWD":/mnt/extra-addons:ro \
  -v /tmp/odoo-i18n-docker.conf:/tmp/odoo-i18n.conf:ro \
  voiceml-odoo:chrome \
  i18n export -c /tmp/odoo-i18n.conf -d test_voiceml -o - voiceml_connector > /tmp/voiceml_connector.pot
docker run --rm --user root --entrypoint odoo --network vml-test \
  -v "$PWD":/mnt/extra-addons:ro \
  -v /tmp/odoo-i18n-docker.conf:/tmp/odoo-i18n.conf:ro \
  voiceml-odoo:chrome \
  i18n export -c /tmp/odoo-i18n.conf -d test_voiceml -o - voiceml_crm > /tmp/voiceml_crm.pot
```

On a push to the `20.0` branch, the OCB entry of the `tests` workflow exports the
templates of every module and uploads the tracked ones. The **Publish translation
templates** workflow then commits them, when it has a push token (`GIT_PUSH_TOKEN`) and
the tested commit is still the tip of the branch.

## Module README

`voiceml_connector/README.rst` is generated from the fragments in
`voiceml_connector/readme/` by the pre-commit hook `oca-gen-addon-readme`, when a
fragment or the manifest has changed. Edit the fragments, not the generated file. The
hosted pre-commit job skips that hook, so run it yourself after editing a fragment
(`pre-commit run oca-gen-addon-readme --all-files`) and commit the regenerated file.
`voiceml_crm/README.md` and `voiceml_twilio_phone/README.md` are written by hand.

The fragments name this repository's own pages as plain paths in code font, such as
`docs/configuration.md`, not as links. Only addresses outside those pages (the project,
its issues and pull requests, VoiceTel and Twilio Support) are written as full URLs.

The store pages, `static/description/index.html` in each add-on, are written by hand,
with local images and styles. The hook does not write them: it replaces only an
`index.html` that it generated itself.

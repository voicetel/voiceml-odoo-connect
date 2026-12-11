# Development

## Repository layout

```
.
├── voiceml_connector/      the Odoo module
├── voiceml_relay/          the relay service (a separate Python package)
├── docker/odoo/            Odoo 19.0 image with the voiceml package
├── docker/odoo-test/       the same, plus Chrome for browser tests
├── compose.yaml            PostgreSQL + Odoo + relay for local development
├── docs/                   this documentation
├── .pre-commit-config.yaml lint and formatting for both components
└── .github/workflows/      pre-commit, Odoo test and relay test workflows
```

The tooling comes from the OCA addons repository template (Odoo 19.0, ruff). The relay
shares the ruff configuration and is excluded from the Odoo-only pylint hooks.

## Conventions

- **Formatting** is whatever `ruff format` and `prettier` produce. Do not hand-format.
- **No suppressions.** Fix what a linter reports; do not add `noqa` or disable comments.
- **Odoo module**: OCA guidelines. User-facing strings go through `self.env._`.
- **Relay**: typed, checked with `mypy --strict`.
- **Markup** is built only with `tools/markup.py`. Never concatenate XML.
- **Provider differences** go in the provider profile, never in an `if`.
- **Every outbound HTTP request has a timeout.**
- **No `cr.commit()`** in module code.
- **Tests never touch the network.**
- **Commit messages** follow the OCA form: `[ADD] voiceml_connector: summary`, also
  `[IMP]` and `[FIX]`; summary under 50 characters, body lines under 80.

## Checks

Run all three before proposing a change.

### 1. pre-commit

```bash
pre-commit run --all-files
```

pre-commit only looks at files git knows about. Add new files first (`git add -N <file>`
is enough), or they are silently skipped.

### 2. Running the Odoo tests

The suite needs Odoo 19.0, PostgreSQL, the `voiceml` package and, for the one browser
test, Chrome and `websocket-client`. The two Dockerfiles provide all of it:

```bash
docker network create vml-test
docker run -d --name vml-db --network vml-test \
  -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres postgres:16

docker build -t voiceml-odoo:test docker/odoo
docker build -t voiceml-odoo:chrome docker/odoo-test

docker run --rm --network vml-test \
  -e HOST=vml-db -e USER=odoo -e PASSWORD=odoo \
  -e VOICEML_TEST_PROVIDER=voiceml \
  -v "$PWD":/mnt/extra-addons:ro voiceml-odoo:chrome \
  odoo -d test -i voiceml_connector --test-enable \
       --test-tags /voiceml_connector --stop-after-init
```

Run it a second time with `VOICEML_TEST_PROVIDER=twilio`. The variable selects the
provider profile the whole suite runs under.

To check coexistence with Odoo's Twilio SMS module, install both:
`-i voiceml_connector,sms_twilio`.

### 3. Relay tests and types

```bash
cd voiceml_relay
pip install -e '.[test]'
pytest --cov
mypy
```

## How the tests are built

### Odoo

`tests/common.py` provides the fixtures everything else uses:

- `VoiceMLSetup._voiceml_setup()` sets the company's provider, Account SID and API key
  and an `https` base URL.
- `mock_api(handler)` routes the SDK through an `httpx.MockTransport`; the handler
  receives each request and returns a response.
- Webhook tests sign real HTTP requests with `voiceml.webhooks.compute_signature` and
  post them to the running test server.

| File                 | Covers                                                               |
| -------------------- | -------------------------------------------------------------------- |
| `test_install.py`    | The module installs; manifest values                                 |
| `test_profile.py`    | Profile loading and schema failures                                  |
| `test_jsonschema.py` | The schema subset                                                    |
| `test_markup.py`     | The element builder                                                  |
| `test_client.py`     | The client factory and error mapping                                 |
| `test_company.py`    | Settings constraints, signature check, technical environments        |
| `test_records.py`    | Numbers, apps, caller IDs, user fields, access rights                |
| `test_sync.py`       | Sync: idempotence, removal, ignored numbers                          |
| `test_webhooks.py`   | The routing matrix through signed requests; signature failures       |
| `test_apps.py`       | Markup, Python and method apps; sandbox escape attempts              |
| `test_calls.py`      | Status ordering, recordings, prices, click-to-call, the audio route  |
| `test_sms.py`        | Sending, receipts, inbound threading and deduplication               |
| `test_agents.py`     | Agents, consent, calling window, the relay methods, the JSON-2 route |
| `test_js.py`         | Runs the Hoot test of the Call button                                |
| `test_benchmarks.py` | Load tests and profiling; excluded from the normal run               |

Markup is always asserted by parsing the XML, never by comparing strings.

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
survive (Odoo down, a refused tool, a model error, a slow stream). Each test runs once
per provider profile.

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

Both components validate with the same small implementation instead of an external
package. Supported keywords: `type`, `enum`, `const`, `required`, `properties`,
`additionalProperties` (boolean), `items`, `minLength`, `maxLength`, `pattern`,
`minimum`, `maximum`, `maxItems`, `oneOf`. A schema using any other keyword is refused,
so a rule cannot be dropped silently.

## Translations

The template is `voiceml_connector/i18n/voiceml_connector.pot`. Regenerate it after
changing strings:

```bash
odoo -d test -i voiceml_connector --i18n-export=/tmp/voiceml_connector.pot \
     --modules=voiceml_connector --stop-after-init
```

## Module README

`voiceml_connector/README.rst` is generated from the fragments in
`voiceml_connector/readme/` by a pre-commit hook. Edit the fragments, not the generated
file.

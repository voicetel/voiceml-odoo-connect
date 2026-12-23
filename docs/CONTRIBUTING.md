# Contributing to VoiceML/TwiML connector

Thank you for helping improve **VoiceML/TwiML connector**. This repository holds the
Odoo modules, the relay service, the browser SDK bundles and their documentation.

VoiceML/TwiML connector is free and community maintained: there are no licence fees and
no required continued development or consulting fees. Contributions of all sizes are
welcome — bug reports, focused fixes, tests, documentation corrections and new
provider-compatible features.

## Before you start

- **Security issues:** do not open a public issue. Report them privately as described in
  [SECURITY.md](../SECURITY.md).
- **Large changes:** open an issue or start a discussion first, so the approach and the
  tests expected can be agreed before you spend time on it. Small fixes can go straight
  to a pull request.
- **New providers or provider differences:** check [Architecture](architecture.md) and
  [Provider profiles](provider-profiles.md). Provider differences belong in the profile
  data (`voiceml_connector/data/provider_profiles.json`) and its schema, not in an `if`
  in a call path.
- **Odoo versions:** `19.0` is the default branch and `20.0` is the Odoo 20 branch.
  Unless a change is specific to Odoo 20, open the pull request against `19.0`; the
  maintainers arrange the forward-port to `20.0`. When you are asked to forward-port a
  change, open a separate pull request against `20.0`, adapt it to the Odoo 20 code, and
  link both pull requests.

## Setting up

Follow [Development](development.md) for the full local setup (Docker images,
PostgreSQL, Odoo and the relay). In short:

1. Install Python 3.12 and the development dependencies from the relevant
   `pyproject.toml` / `requirements.txt`.
2. Install [pre-commit](https://pre-commit.com/) and enable the hooks:
   ```bash
   pre-commit install
   pre-commit run --all-files
   ```
3. Install the Odoo modules in a throwaway database for testing. Never point a test
   database or a test run at a production provider account.

Never commit credentials, API keys, account SIDs, tokens, real customer data or real
phone numbers. Tests and examples use fictional names, `example.com` addresses and the
`555-0100` to `555-0199` number range.

## Standards and best practices

The detailed conventions live in [Development: Conventions](development.md#conventions).
The most important rules are:

- **Make focused changes.** One problem per pull request. Do not mix refactoring,
  formatting churn and behaviour changes unless the refactoring is part of the fix.
- **Match the existing code.** Read the nearby models, views, helpers and tests before
  adding something new. Reuse the sync mixin, provider profile, markup builder and test
  fixtures rather than duplicating them.
- **Formatting is automatic.** Use the output of `ruff format` and `prettier`; do not
  hand-format or add suppression comments (`# noqa`, `# type: ignore`, disabled lint
  rules). Fix what the tool reports.
- **Odoo code follows OCA guidelines.** User-facing strings go through `self.env._`. New
  models need access rules and record rules. Never call `cr.commit()` in module code.
  Every outbound HTTP request needs a timeout.
- **Markup is built with `tools/markup.py`.** Never concatenate XML strings.
- **Keep provider paths shared.** Differences between VoiceTel and Twilio are data in
  the provider profile. Changes must work under both profiles.
- **The relay is typed and strict.** `mypy --strict` and the coverage floor are part of
  the checks.
- **Tests never touch the network.** Provider APIs are mocked with `httpx.MockTransport`
  (`mock_api` / `FakeSip`), webhooks are signed locally, and only loopback sockets are
  allowed. Add a regression test for every bug fix and a focused test for every new
  behaviour.
- **Respect the browser test rules.** If you add browser tests, list their files in the
  module manifest under `web.assets_unit_tests`; otherwise the runner starts the whole
  repository's browser suite and times out. Tests that provoke an Odoo `WARNING` wrap it
  in `assertLogs`, and a new model needs an access rule.
- **Update the documentation with the code.** User-visible changes belong in the
  relevant page under `docs/`, in British spelling. Keep facts in their canonical home
  (limits in [Known limitations](limitations.md), release notes in
  [Upgrading](upgrading.md)) and link rather than repeat them.
- **Translation templates are generated.** Add translatable strings with `self.env._`;
  when changing strings, refresh the affected `.pot` template as described in
  [Development: Translations](development.md#translations). Do not edit generated `.pot`
  files by hand.
- **Generated files stay generated.** `voiceml_connector/README.rst` comes from the
  fragments in `voiceml_connector/readme/`. Edit the fragments and regenerate it with
  the OCA tooling. The Apps Store pages at `static/description/index.html` are
  maintained manually with local images and styles; edit them directly rather than
  regenerating them from README fragments. Manifest version bumps, release headings and
  tags are done by the maintainers.
- **Third-party code needs its notice.** Do not copy code or assets without recording
  their licence and source in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
  Vendored browser bundles are updated with `scripts/update-voiceml-rtc.sh`, not by
  hand.
- **Commits and pull requests are authored by people.** Commit under your own name and
  do not add tool-generated attribution footers or bot co-author trailers to commits,
  pull requests, comments, code or documentation.

## Checks before opening a pull request

Run the checks relevant to your change and include the results in the pull request. CI
runs them again, and a pull request is merged when its checks are green.

### 1. Pre-commit

```bash
git add -N <new-file>   # or stage the file: pre-commit skips untracked files
pre-commit run --all-files
```

This covers formatting, linting, XML/YAML checks, translation template checks, the
documentation single-home check and other repository guards. Fix failures rather than
skipping hooks.

### 2. Odoo tests

Run the Odoo suite under **both** provider profiles (`VOICEML_TEST_PROVIDER=voiceml` and
`VOICEML_TEST_PROVIDER=twilio`). The Docker setup and exact commands are in
[Development: Running the Odoo tests](development.md#2-running-the-odoo-tests). Run the
whole suite for changes to the connector, CRM add-on or Twilio add-on; a focused test
run is useful while developing, but note both profiles in the pull request. The browser
tests are included in the suite and need the Chrome-based test image.

### 3. Relay tests and types

For changes under `voiceml_relay/`:

```bash
cd voiceml_relay
pip install -e '.[test]'
pytest --cov --cov-fail-under=95
mypy
```

The relay checks run on Python 3.12 and on legacy Python 3.10; keep both passing.

### 4. SDK and production-image checks

- Browser SDK changes: run the updater's checks
  (`scripts/update-voiceml-rtc.sh --verify voiceml` / `--verify twilio`) and the browser
  tests.
- Dependency or Docker changes: check that the production images still build and pass
  both provider profiles. The repository's `production images` workflow does this.

### 5. Screenshots

If you change a form or page shown in [Screenshots](screenshots.md), take the picture
again with `bash scripts/screenshots/run.sh <name>` using the fictional data of
`scripts/screenshots/seed.py`, inspect it, and update `scripts/screenshots/capture.py`
when adding a new picture.

## Commit messages

Use the OCA form, with a module or component scope:

```text
[FIX] voiceml_connector: keep business hours across reloads
[ADD] voiceml_relay: support a new provider capability
[DOC] docs: explain the upgrade runbook
```

- Prefix with `[ADD]`, `[IMP]`, `[FIX]`, `[DOC]` or `[REL]` as appropriate.
- Keep the summary under 50 characters and body lines under 80.
- Explain the problem and the approach in the body when it is not obvious.
- Reference the issue with `refs #<number>` when one exists; a closing reference can be
  used only when the change is merged.
- Do not mix unrelated changes into one commit or pull request.

## Pull requests

1. **Branch from the right base.** Branch from `19.0` (or `20.0` for a forward-port or
   Odoo 20-specific change). Use a descriptive branch name and do not push directly to
   the default branch.
2. **Keep the branch current.** Rebase or merge the base branch when needed; do not
   force-push after review has started unless a maintainer asks you to.
3. **Describe the change.** Start the pull request title with the OCA prefix and scope
   used in commits. In the body explain:
   - what changed and why;
   - how you tested it (commands, profiles, and outcomes);
   - any migration, configuration or documentation impact;
   - the linked issue or original pull request for a forward-port.
4. **Make review easy.** Add screenshots for visible UI changes (with fictional data),
   note any deliberate omissions, and call out behaviour changes that need a second
   look. Keep review comments focused and resolve them with commits or an explanation.
5. **Wait for green checks.** On a pull request, CI runs pre-commit; the Odoo suite on
   Odoo 19 under the VoiceML profile and under the Twilio profile, once more under the
   Twilio profile with Odoo's `sms_twilio` installed, and on OCB 19 under the VoiceML
   profile with the oldest supported `voiceml` package; the dependency and script
   checks; the production images, built and tested under both profiles; the bundled SDK
   checks; and CodeQL code scanning. The relay workflow (tests on Python 3.10 and 3.12,
   types and the image health check) runs only when the relay changes. Fix a failed
   check before asking for a merge.
6. **Merging.** Maintainers squash-merge accepted pull requests into `19.0` (or `20.0`)
   and handle release versioning and tags. If you are asked to forward-port, open the
   `20.0` pull request after the `19.0` change is merged and verify it there too.

## Licensing

This project is licensed under the
[MIT License with the Commons Clause License Condition](../LICENSE). By contributing,
you agree that your contributions are licensed under the same terms. Third-party
components remain under their own terms and must be recorded in
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

VoiceML/TwiML connector is an independent product by VoiceTel. Twilio is a trademark of
Twilio Inc. VoiceTel is not affiliated with or endorsed by Twilio.

## Further reading

- [Development](development.md): repository layout, local setup, all checks and
  extension points
- [Architecture](architecture.md): the components and how they fit together
- [Call routing](call-routing.md) and [Webhooks](webhooks.md): request and event flows
- [Browser phone](browser-phone.md): panel, SDK and browser test reference
- [Security model](security.md): groups, record rules and secrets
- [Documentation index](README.md): the rest of the documentation by reader

# Security policy

## Supported branches

Security fixes are made on the maintained release branches:

| Branch | Supported |
| ------ | --------- |
| `19.0` | Yes       |
| `20.0` | Yes       |

Older branches and tags do not receive security fixes. If a report concerns an older
release, please confirm whether the issue also affects a maintained branch.

## Reporting a vulnerability

Please do **not** open a public issue for an unpatched vulnerability. Use GitHub Private
Vulnerability Reporting, which is enabled on this repository:

- Open <https://github.com/voicetel/voiceml-odoo-connect/security/advisories/new>
  directly, or
- Go to the repository's
  [**Security**](https://github.com/voicetel/voiceml-odoo-connect/security) tab and
  click **Report a vulnerability**.

This opens a private advisory visible only to you and the repository maintainers.
Discussion of the report, the fix and its release stays in that private thread.

## What to include in a report

Please include:

- **Affected module and branch**: for example `voiceml_connector`, `voiceml_crm`,
  `voiceml_twilio_phone` or `voiceml_relay`, on `19.0` or `20.0`.
- **Version**: the module manifest version or the commit SHA you tested.
- **Steps to reproduce**: required configuration, example requests or payloads, and
  actual versus expected behaviour. Please redact real API keys, tokens and phone
  numbers.
- **Impact**: who can trigger it (an unauthenticated caller, a webhook request, an
  authenticated user or an administrator) and what data or actions are affected.

A suggested fix or mitigation is welcome but not required. Please allow time for a fix
to be prepared and released before publishing details.

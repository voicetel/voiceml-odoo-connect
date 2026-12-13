# VoiceML CRM for Odoo 19

Install **VoiceML CRM** alongside **CRM** and **VoiceML Connector**. There is no
separate provider setup. Users need access to both CRM and VoiceML.

- On a lead or opportunity, **VoiceML Calls** opens its call history. The count and the
  list respect VoiceML's company and call-owner rules.
- **Call via Callback** rings your configured phone and then dials the lead. This links
  the call to the record directly, even if multiple leads share its number.
- When an unlinked call in the VoiceML log ends, it links automatically if the other
  party's number matches exactly one active lead or opportunity in the same company that
  is not won. Existing record links take precedence. An ambiguous match stays unlinked.
- Use **Create CRM Lead** on an unlinked call to create one under your normal CRM
  permissions. A linked call's status and duration appear in the lead's chatter.

Outbound browser calls to an international phone number on the VoiceML provider are
added to history after VoiceML confirms the final result. Dialing a phone field on a
lead takes precedence over automatic matching, provided the lead still matches that
number and is accessible. Extension calls and direct SIP calls on other providers are
not imported; **Call via Callback** offers record-linked calling on both providers.

To process saved human-call recordings, enable **Transcribe and Summarize Recorded
Calls** in the company's VoiceML settings. Set a speech model and configure a model API
base URL, language model, and API key if required. The API must support
`/audio/transcriptions` and `/chat/completions`. Odoo uses a completed transcript from
the phone provider when available. Otherwise it sends the saved WAV recording (up to 25
MB) to the model API. It sends the transcript for summarization and stores both results
on the call. This feature belongs to VoiceML Connector and works without this add-on;
its settings and limits are described in
[Recorded-call analysis](../docs/configuration.md#10-recorded-call-analysis).

The **VoiceML** tab on a lead shows the latest processed call summary that the current
user has permission to read. **VoiceML Calls** opens the history and the full
transcripts.

Installation, upgrading and the rest of the documentation are in
[docs/](../docs/README.md); day-to-day use is in the
[User guide](../docs/user-guide.md#calls-on-leads-and-opportunities).

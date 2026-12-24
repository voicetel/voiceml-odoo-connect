# VoiceML CRM for Odoo 19 and 20

Install **VoiceML CRM** alongside **CRM** and **VoiceML/TwiML connector**. There is no
separate provider setup. Users need access to both CRM and VoiceML.

![An opportunity with the VoiceML Calls button and the summary of the latest recorded call](../docs/images/crm-lead.png)

- On a lead or opportunity, **VoiceML Calls** opens its call history. The count and the
  list respect VoiceML's company and call-owner rules.
- **Call via Callback** rings your configured phone and then dials the lead. This links
  the call to the record directly, even if multiple leads share its number.
- When an unlinked call in the VoiceML log ends, it links automatically if the other
  party's number matches exactly one active lead or opportunity in the same company that
  is not won. Existing record links take precedence. An ambiguous match stays unlinked.
- Use **Create CRM Lead** on an unlinked call to create one under your normal CRM
  permissions. When a linked call ends, the lead's chatter notes that a call was logged;
  its status and duration stay on the call, under **VoiceML Calls**.
- Merging leads moves their calls to the lead that is kept. Deleting a lead unlinks its
  calls, so **Create CRM Lead** can link them to a new one.
- A lead made for a call or text by **Create a Record From Calls** belongs to the
  number's **Ring User**, or is unassigned, never to the technical user that made it.

Calls placed from the browser phone are added to history when the provider reports them,
on both providers, and their status follows the call to its end. Dialling a phone field
on a lead, from the browser phone or by callback, links the call to that lead, ahead of
automatic matching, provided the lead has that number and is accessible when the call is
placed. The number is read in the lead's country. The note is added to the lead once.
**Call via Callback** offers record-linked calling without the browser phone.

To process saved human-call recordings, enable **Transcribe and Summarize Recorded
Calls** in the company's VoiceML settings. Set a speech model and configure a model API
base URL, language model, and API key if required. The API must support
`/audio/transcriptions` and `/chat/completions`. Odoo uses a completed transcript from
the phone provider when available. Otherwise it sends the saved WAV recording (up to 25
MB) to the model API. It sends the transcript for summarization and stores both results
on the call. This feature belongs to VoiceML/TwiML connector and works without this
add-on; its settings and limits are described in
[Recorded-call analysis](../docs/configuration.md#11-recorded-call-analysis).

The **VoiceML** tab on a lead shows the latest processed call summary that the current
user has permission to read. **VoiceML Calls** opens the history and the full
transcripts.

Installation, upgrading and the rest of the documentation are in
[docs/](../docs/README.md); day-to-day use is in the
[User guide](../docs/user-guide.md#calls-on-leads-and-opportunities).

VoiceML/TwiML connector is free and community maintained: there are no licence fees and
no required continued development or consulting fees.

Trademark notice: VoiceML/TwiML connector is an independent product by VoiceTel. Twilio
is a trademark of Twilio Inc. VoiceTel is not affiliated with or endorsed by Twilio.

**Project, provider, privacy and support:**
[project, privacy and support boundaries](../README.md#support-and-project-links). The
project is community-driven and source-available. Connector/add-on issues go to
[GitHub Issues](https://github.com/voicetel/voiceml-odoo-connect/issues), and
[pull requests](https://github.com/voicetel/voiceml-odoo-connect/pulls) are welcome.
VoiceTel service and account issues go to VoiceTel; Twilio account, API and TwiML issues
go to Twilio.

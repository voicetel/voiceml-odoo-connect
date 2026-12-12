# VoiceML CRM for Odoo 19

Install **VoiceML CRM** alongside **CRM** and **VoiceML Connector**. There is no
separate provider setup. Users need access to both CRM and VoiceML.

- On a lead or opportunity, **VoiceML Calls** opens its call history. The count and the
  list respect VoiceML's company and call-owner rules.
- **Call via Callback** rings your configured phone and then dials the lead. This links
  the call to the record directly, even if multiple leads share its number.
- When an unlinked call in the VoiceML log ends, it links automatically if the other
  party's number matches exactly one active, open lead or opportunity in the same
  company. Existing record links take precedence. An ambiguous match stays unlinked.
- Use **Create CRM Lead** on an unlinked call to create one under your normal CRM
  permissions. A linked call's status and duration appear in the lead's chatter.

Outbound browser calls to an international phone number on the VoiceML provider are
added to history after VoiceML confirms the final result. Dialing a phone field on a
lead takes precedence over automatic matching, provided the lead still matches that
number and is accessible. Extension calls and direct SIP calls on other providers are
not imported; **Call via Callback** offers record-linked calling on both providers.

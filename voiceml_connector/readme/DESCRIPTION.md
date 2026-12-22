Connects Odoo to [VoiceTel](https://voicetel.com) [VoiceML](https://voicetel.com/voiceml/), a voice and messaging platform that follows
Twilio's TwiML and REST API contract. Calls to your numbers ring the right user on
their own phone, run a call flow (a spoken menu, a ring group, or an app), or reach
an AI voice agent. A browser phone in the web client, running the provider's own RTC
SDK, places calls, rings for calls to the user, holds them, transfers them to a number
or to a colleague, runs controlled conferences with invitations and participant state,
routes inbound calls to company queues for agent pickup, parks them for a colleague to
pick up, places video calls between colleagues on VoiceML, and shows the user's
texts as conversations by number, with replies and picture messages sent from the panel
and received images and supported files as access-checked attachments, a number card
with the contact's recent calls, texts and records, and the user's call activities.
Calls, recordings, voicemail,
transcripts and SMS are logged on the contact, and stored recordings of ordinary
calls can be transcribed and summarised through a model API. The account's SIP
domains, extensions, trunking and BYOC are loaded into Odoo and changed from it. The
optional
`voiceml_crm` add-on links calls to CRM leads and opportunities. The same module
also works against Twilio when the provider is switched.

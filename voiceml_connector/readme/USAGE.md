- **Numbers**: route each synced number to one destination — a user (ring their own
  phone, with optional screening and voicemail), a ring group (several users at once), a
  spoken menu, an app (markup / Python / method call flow), or an AI agent. A number with
  no destination answers with a polite message.
- **Browser phone**: map a user to a VoiceML SIP credential (their extension); a phone
  icon in the web client registers over WebSocket and dials, answers, mutes, sends DTMF
  and transfers. Inbound calls to `sip:<extension>@<domain>` ring that user.
- **Business hours**: answer calls to a user only inside a weekly schedule; outside it,
  play a message or go to voicemail.
- **Call recording and transcription**: record ordinary calls to a user, and ask the
  provider to transcribe voicemail (US English).
- **Record linking**: create or link a business record (lead, ticket, …) from a call,
  automatically or with the **Create Record** button.
- **Apps and menus**: a TwiML template, a Python snippet returning `E(...)` elements, a
  model method named `voiceml_route_*`, or a spoken menu of digit choices.
- **Caller IDs**: verify external numbers by call, and pick one default.
- **Click-to-call**: every partner and phone field shows a call button that rings your
  own phone first, then dials the number.
- **AI agents**: configure the greeting (it must disclose an AI/assistant), system
  prompt, language, voice, calling window and tools; then call a contact from the agent
  list, or route a number to the agent. The agent answers through the relay, running its
  tools (find/update contact, create record, schedule callback, log note, transfer, end
  call, press keys, switch language) and transfers the caller to a handoff target on
  request. Outbound agent calls need recorded, unrevoked AI-call consent on the contact.
- **SMS**: send from the composer with the company's VoiceML number; inbound SMS lands
  on the conversation that last messaged that number, or on the number's configured
  record, or on the matched partner. Delivery receipts update the SMS state.
- **Calls and recordings**: every call is logged on the contact with its recording,
  voicemail, transcript, summary and price; a missed call notifies the user.

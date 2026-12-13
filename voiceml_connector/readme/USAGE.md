- **Numbers**: route each synced number to one destination — a user (ring their own
  phone, with optional screening and voicemail), a ring group (several users at once), a
  spoken menu, an app (markup / Python / method call flow), or an AI agent. A number with
  no destination answers with a polite message.
- **Browser phone**: map a user to a VoiceML SIP credential (their extension); a phone
  icon in the web client registers over WebSocket and dials, answers, mutes, holds and
  resumes, sends DTMF and transfers, with a contact search and favourites. SIP calls to
  `sip:<extension>@<domain>` ring it; calls to a number routed to the user ring their
  own phone instead.
- **Business hours**: answer calls to a user only inside a weekly schedule and its
  holidays; outside it, play a message or go to voicemail.
- **Call recording and transcription**: record ordinary calls to a user, and ask the
  provider to transcribe voicemail (US English). With **Transcribe and Summarize
  Recorded Calls** on, a stored recording gets a transcript and a summary, shown on the
  call under **Recording Transcript and Summary**.
- **Record linking**: create or link a business record (lead, ticket, …) from a call,
  automatically or with the **Create Record** button.
- **Apps and menus**: a TwiML template, a Python snippet returning `E(...)` elements, a
  model method named `voiceml_route_*`, or a spoken menu of digit choices.
- **Caller IDs**: verify external numbers by call, and pick one default.
- **Click-to-call**: every phone field shows a call button. With a registered browser
  phone it dials from the browser; otherwise it rings your own phone first, then dials
  the number.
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
  voicemail, transcript, summary and price; a missed call notifies the user. Calls from
  the browser phone are logged on the VoiceML provider, for international-format
  numbers, once the provider confirms them; on Twilio, the optional
  `voiceml_twilio_phone` add-on logs them from Twilio's call events.
- **CRM**: with the `voiceml_crm` add-on, leads and opportunities show their calls and
  the latest recorded-call summary, and offer **Call via Callback**.

- **Numbers**: route each synced number to a user (ring their own phone, with
  optional screening), an app (markup / Python / method call flow), or an AI
  agent. A number with no destination answers with a polite message.
- **Apps**: a TwiML template, a Python snippet returning `E(...)` elements, or
  a model method named `voiceml_route_*`.
- **Caller IDs**: verify external numbers by call, and pick one default.
- **Click-to-call**: every partner and phone field shows a call button that
  rings your own phone first, then dials the number.
- **AI agents**: configure the greeting (it must disclose an AI/assistant),
  system prompt, language, voice, calling window and tools; then call a
  contact from the agent list, or route a number to the agent. The agent
  answers through the relay, running its tools (find/update contact, create
  record, schedule callback, log note, transfer, end call, press keys,
  switch language) and transfers the caller to a handoff target on request.
  Outbound agent calls need recorded, unrevoked AI-call consent on the
  contact.
- **SMS**: send from the composer with the company's VoiceML number; inbound
  SMS lands on the conversation that last messaged that number, or on the
  number's configured record, or on the matched partner. Delivery receipts
  update the SMS state.
- **Calls and recordings**: every call is logged on the contact with its
  recording, voicemail, transcript, summary and price.

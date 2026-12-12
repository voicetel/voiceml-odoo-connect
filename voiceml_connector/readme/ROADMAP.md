- Live verification against a real VoiceML account and a real Twilio account: sync,
  every routing path (including ring groups, menus and the browser phone), screening,
  voicemail and its transcription, recordings, click-to-call, caller-ID verification,
  SMS both ways with receipts, the price cron, an inbound agent call using each tool, a
  transfer, consent-gated outbound calls, and a tampered-callback rejection.
- Transcription of ordinary (caller-to-user) calls: the provider transcribes the
  recording (the same mechanism as voicemail, or the live transcription API); request it
  on recorded user calls and store the text. Summaries of ordinary calls would follow
  the same relay summarisation the agent already uses.
- A settings button to mint the relay API key (today it is a documented provisioning
  command).

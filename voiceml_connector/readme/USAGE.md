- **Numbers**: route each synced number to one destination — a user (ring their own
  phone, with optional screening and voicemail), a ring group (several users at once), a
  queue, a spoken menu, an app (markup / Python / method call flow), or an AI agent. A number with
  no destination answers with a polite message.
- **Browser phone**: a phone icon in the web client registers with the provider's RTC
  SDK and dials phone numbers, answers, mutes, sends DTMF, holds and resumes (in the
  call on VoiceML, through a hold queue on Twilio), and makes blind transfers, and
  attended transfers after a consultation, to a phone number or to a colleague. Start a
  conference to invite numbers or colleagues, see and remove participants, and end the
  room; browser invitations expire after two minutes, and a host who never joins is
  cleaned up after five minutes. An inbound queue lets agents pick up waiting callers
  from the **Queues** tab by call-specific dequeue to the agent's browser; full, timeout and abandoned calls
  take the fallback. A second call during a call can be declined, or answered with the first on hold; on
  VoiceML the two calls can be switched between, and a call held to dial another. A colleague is rung like any call to them; the call records
  who transferred it and to whom. **Park** puts a call in one of the company's parking
  slots (Settings › VoiceML › Browser Phone › Call Parking, six by default), and any
  VoiceML user of the company picks it up from the **Parked** tab; a parked call nobody
  picks up within three minutes rings the user who parked it. Colleagues can also be called by name; the call is
  logged as an **Internal** call that both users see. On VoiceML, with **Video Calls
  Between Colleagues** on, the camera button beside a colleague places a video call to
  their browser; it is not recorded. With **Ring Browser Phone**, calls to the user ring
  it together with their own phone.
- **Recording from the browser phone**: under the company's **Record Browser Calls**,
  nothing is recorded (**Off**, the default), a **Record** button starts and stops a
  recording (**User's Choice**; each start is a new recording), or every call placed or
  answered in the browser is recorded from the answer and cannot be stopped
  (**Always**). The call form lists them under **Browser Recordings**, each downloaded
  into its own attachment.
- **Do Not Disturb**: a panel button (for an hour) or **Do Not Disturb Until** in the
  user's preferences. Until then nothing rings the user: calls go to their voicemail,
  and ring groups, transfers, agent handoffs and colleagues' calls pass them by.
- **The phone panel**: the dial field searches colleagues by name, with their status (on
  a call, Do Not Disturb, no phone, online or away), and contacts by name or number;
  tabs list the user's recent calls, with what became of each, and their favourites,
  numbers and colleagues. A caller card names the contact or the colleague, or offers to
  create a contact; keyboard digits send tones; the systray
  shows a call's duration and a **Hang up** button. The ringer can be muted, and desktop
  alerts can announce a call to a hidden page. The sliders button chooses the
  microphone, speaker and ringtone (the last two where the browser can choose an
  output), tests the microphone and the speaker in the browser, and reconnects the
  phone.
- **Texts in the panel**: the **Messages** tab lists the user's conversations by
  number, with the contact's name, the last text and an unread count (also on the
  systray icon). A conversation shows its latest 50 texts and sends a reply, posted on
  the conversation's record and sent as any SMS of the company. A number is texted from
  the dial field, a recent call or the caller card; during a call the **Messages**
  button shows the conversations beside it. Received images and supported files appear
  as attachments, images inline and other formats as downloads, when both the file and
  its record are readable. The paperclip button attaches up to ten supported pictures or
  files totalling 5 MB to a reply, including a picture-only message, when the sending
  number supports MMS. Users see only the texts on records they may read, and each user
  has their own unread counts.
- **Number card**: the address-card icon on the caller card, a recent call, a contact
  found from the dial field or an open conversation shows the number's contact, its
  latest twelve calls and texts, and the contact's leads, sales orders, purchase orders,
  helpdesk tickets, tasks and repair orders the user may read, with counts (one opens
  directly, several give a list, the plus creates one). From the card the user calls,
  texts or emails, opens or creates the contact, and logs a call made elsewhere, which
  is posted as a note on the contact.
- **Call activities**: the **Activities** tab lists the user's own call activities,
  filtered overdue, today and upcoming. Call from one (a lead's activity logs the call
  on the lead), reschedule it, or mark it done with what came of the call, optionally
  with the latest call's summary and a follow-up to-do for the next day.
- **Practice**: the graduation cap in the browser phone's header ("Practice with a
  simulated phone"), or **Practice** where the company's browser phone is not set up,
  swaps the phone for a simulated one in the current page, for training, with no setup.
  Every VoiceML user has the phone icon for it. Practice calls ring briefly and are
  answered, **Incoming call** makes a simulated caller ring, and mute, hold, tones, two
  lines and consulting work as on a real call; a transfer only says what would happen.
  Parking, recording and calls from the user's phone are off. Practice calls reach
  nobody and are never logged, and no text is sent; activities and the other records in
  the panel stay real. **Leave practice** signs the real phone in again.
- **Mini phone**: during a call, **Shrink to a mini phone** (the compress icon) closes
  the panel and keeps the call in a mini phone: the caller, the duration, "On hold" when
  held, **Mute**, **Hold**, a keypad for tones, **Back to the panel** and **Hang up**.
  In Chromium-based browsers it opens in a small window of its own (Document
  Picture-in-Picture) that stays above other windows; elsewhere it stays in the bottom
  right corner of the page. Closing it, or its window, shows the panel again and never
  ends the call; it closes when the call ends. Keys pressed in its window send no tones:
  its keypad does.
- **Several tabs**: with several Odoo tabs open in one browser, one tab holds the phone
  (the first opened; the next takes over when it is closed): it alone registers, rings
  and has the audio. The other tabs say "The phone is in another tab.", open when a call
  rings or waits there, and answer, reject, mute, hold, switch lines, take or decline a
  second call, resume or end a call in the hold queue and hang up in that tab; the
  keypad, transfers, parking, recording and the mini phone stay in the tab with the
  phone. They say when that tab is practising. A **Call** button in any tab dials
  through it when it is ready, on no call, not practising and placing calls from the
  browser; otherwise the button places its callback.
  **Use this tab** moves the phone between calls. A browser without BroadcastChannel or
  Web Locks registers the phone in every tab.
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
- **SIP**: under **VoiceML › Configuration › SIP**, **New Extension** gives a user a desk
  phone or softphone line in one step and shows its password once; domains, credential
  lists, IP access lists, trunking and BYOC are loaded from the account with **Load SIP
  Configuration** and changed at the provider when saved. A call to a user does not ring
  On VoiceML a user's preferred extension rings with their phone and browser, and a
  desk phone's calls go through Odoo once its domain has **Route Calls to Odoo**.
- **Click-to-call**: Odoo's Call buttons call through VoiceML, and lists show one too. With a registered browser
  phone it dials from the browser; otherwise it rings your own phone first, then dials
  the number. With a **VoiceML Phone** set, the laptop icon in the browser phone's
  header ("Place calls from your phone") makes the panel place your calls to numbers
  that way too; colleagues are still called from the browser.
- **AI agents**: configure the greeting (it must say that the caller is speaking with
  an AI: "AI", or a word such as "virtual", "automated" or "artificial"), system
  prompt, language, voice, calling window and tools; then call a contact from the agent
  list, or route a number to the agent. The agent answers through the relay, running its
  tools (find/update contact, create record, schedule callback, log note, transfer, end
  call, press keys, switch language) and transfers the caller to a handoff target on
  request. Outbound agent calls need recorded, unrevoked AI-call consent on the contact.
- **SMS and picture messages**: send text from the composer with the company's VoiceML
  number, or attach up to ten supported files totalling 5 MB from an MMS-capable sender;
  inbound SMS lands on the conversation that last messaged that number, or on the
  number's configured record, or on the matched partner, with supported inbound media
  downloaded as access-checked attachments. Delivery receipts update the SMS state.
  Texts and pictures to and from a number also show in the browser phone's conversation
  with that number.
- **Calls and recordings**: every call is logged on the contact with its recording,
  voicemail, transcript, summary and price; a missed call notifies the user. Calls from
  the browser phone are logged from the provider's call events, on both providers.
- **CRM**: with the `voiceml_crm` add-on, leads and opportunities show their calls and
  the latest recorded-call summary, and offer **Call via Callback**.

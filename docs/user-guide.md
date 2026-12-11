# User guide

This page is for people who use the module day to day. You need the **VoiceML / User**
group; ask an administrator if you do not see the **VoiceML** menu.

## Set up your phone

Open **My Preferences** (your name, top right) and the **VoiceML** tab.

1. **VoiceML Phone**: your own phone number, in international form, for example
   `+15551234567`. This is the phone that rings.
2. **Ring Timeout**: how many seconds it rings before the caller goes to your voicemail.
3. **Screen Calls**: leave it on if your phone has its own voicemail. See
   [Call screening](#call-screening).
4. **Outgoing Caller ID**: the number people see when you call them. Leave it empty to
   use your company's default.
5. **Voicemail Greeting**: the text read to a caller who reaches your voicemail.

## Receive a call

When someone calls a company number that is routed to you, your own phone rings. There
is nothing to open in Odoo.

### Call screening

With **Screen Calls** on, you hear "Call from _name or number_. Press 1 to accept." when
you pick up.

- Press **1**: you are connected to the caller.
- Press anything else, or nothing for ten seconds: your leg ends.

The caller hears ringing the whole time. Screening exists so that your mobile's own
voicemail cannot answer a business call: a voicemail system never presses 1.

### Voicemail

If you do not answer within your ring timeout, are busy, or have no VoiceML Phone set,
the caller hears your greeting and can leave a message of up to two minutes. When you
miss a call you get a "Missed call from ..." notification; the voicemail notice follows
separately if a message was left. You get a notification, "New voicemail from _name or
number_", and the message appears on the call in **VoiceML › Calls**, as an attachment
in the **Voicemail** field once it has been downloaded, and as text in the **Voicemail
Transcript** field when the company transcribes voicemail.

## Make a call

Every phone number field in Odoo shows a **Call** link next to it, on contacts, leads
and anywhere else.

1. Click **Call**. A notice says "Calling you on _your number_".
2. Your own phone rings. Answer it.
3. With call screening on, you hear "Press 1 to place your call." Press **1**.
4. The number is dialled, showing your outgoing caller ID.

If you see an error instead:

| Message                                                            | What to do                                                |
| ------------------------------------------------------------------ | --------------------------------------------------------- |
| Set your VoiceML phone in your preferences first.                  | Fill in **VoiceML Phone**                                 |
| _number_ is not a valid phone number.                              | Write the number in international form, starting with `+` |
| Sync a number, choose a caller ID and use an https base URL first. | Ask an administrator: the account is not fully set up     |

## The browser phone

If an administrator mapped a VoiceML extension to you, a phone icon appears in the
top-right corner of the web client. Click it to open the dialer: it shows **Ready** once
registered, with a keypad to call a number, answer/reject for incoming calls, mute, DTMF
and a transfer field. The phone registers over WebSocket with your extension's username,
password and domain; you need a browser that allows microphone access.

## See your calls

**VoiceML › Calls** lists the calls you made or received, and calls an AI agent
transferred to you. Administrators see everyone's.

| Column    | Meaning                                                                                 |
| --------- | --------------------------------------------------------------------------------------- |
| Date      | When the call was logged                                                                |
| Direction | Inbound or Outbound                                                                     |
| From / To | The numbers                                                                             |
| Partner   | The contact whose phone number matches                                                  |
| User      | The person who took or placed the call                                                  |
| Status    | Queued, Initiated, Ringing, In Progress, Completed, Busy, Failed, No Answer or Canceled |
| Duration  | Seconds                                                                                 |
| Price     | Shown when the company fetches call prices                                              |

Open a call to see its recording and voicemail, and the linked business record. **Create
Record** makes a record of the number's target model for this call; **Open Record**
opens it once it exists. If a **Listen** button is shown, the audio could not be stored
in Odoo (it failed to download, or it is larger than the limit); the button plays it
directly from the provider for as long as the provider keeps it. "This recording is gone
from the provider." means it no longer exists.

When a call with a known contact ends, a one-line note is added to that contact's
chatter, for example "Inbound call completed, 42 s (Jane Doe)."

## Send a text message

Use Odoo's usual **Send SMS** action on a contact or record. If your company sends SMS
through VoiceML:

- The message leaves from the company's default SMS number.
- **Send From** in the composer lets you pick another company number for this message.
- The message's status in the chatter follows the delivery receipts: sent, delivered, or
  failed with a reason.

A failed message can be sent again with Odoo's normal resend action.

## Receive a text message

A reply arrives in the chatter of the record you texted from. A message from someone you
have not texted lands on the record your administrator configured for that number, or on
the sender's contact; if the number is unknown, a contact is created with the number as
its name. Picture messages arrive as links.

## Call a contact with an AI agent

Use this only for contacts who have agreed to receive calls from an AI agent.

1. Open the contact. On the **AI Call Consent** tab, record how and when the contact
   agreed: consent type, source, date and scope.
2. Press **AI Call** at the top of the contact.
3. Open the agent you want and press **Call the Contact**.

The call is refused when:

| Message                                                    | Reason                                               |
| ---------------------------------------------------------- | ---------------------------------------------------- |
| Record complete, unrevoked AI-call consent before calling. | A consent field is empty, or the consent was revoked |
| The AI-call consent date cannot be in the future.          | Fix the date                                         |
| The partner is outside the agent's calling window.         | It is too early or too late for that agent's hours   |
| The partner needs a valid E.164 phone number.              | The contact's phone number is missing or malformed   |
| Choose an active agent of the current company.             | The agent is archived, or belongs to another company |

When the call is placed you are taken to its record. After it ends, the **AI Agent**
section shows the outcome, a transcript and a short summary.

### What the outcome means

| Outcome      | Meaning                                               |
| ------------ | ----------------------------------------------------- |
| completed    | The caller hung up                                    |
| hangup       | The agent ended the call                              |
| transfer     | The agent transferred the caller to a person          |
| machine      | An answering machine or fax answered an outbound call |
| max_duration | The call reached the agent's maximum duration         |
| max_turns    | The call reached the agent's maximum number of turns  |
| idle         | Nobody spoke for the idle timeout                     |
| error        | The language model, the relay or the session failed   |

## When an agent transfers a caller to you

If you are one of an agent's handoff targets, the agent can transfer a caller to your
VoiceML Phone. It rings like any other call, with screening if you have it on, and falls
back to your voicemail if you do not answer.

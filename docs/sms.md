# SMS

For the administrator enabling SMS and the operator or developer tracing a message.
Before: [Configuration](configuration.md). Next: [User guide](user-guide.md) or
[Known limitations](limitations.md).

The module plugs into Odoo's standard SMS framework. Composing, templates, mass SMS, the
SMS queue and the resend action all work as usual; only the transport changes.

## Enabling

**Settings › VoiceML › SMS**

1. Switch on **Send SMS via the Voice Provider**.
2. Choose the **Default SMS Number**, one of the company's synced numbers.

Switching it on also shows **Send From** and **Attachments** in the SMS composer, to
VoiceML users.

The switch is per company. Companies without it keep whatever SMS provider they had,
including Odoo's own gateway or `sms_twilio` if that module is installed. When both this
switch and `sms_twilio`'s provider selection are set for a company, this module wins.

## Sending

- Each recipient is one REST request (`messages.create`) with the body, the sender and a
  status callback URL unique to that message: `/voiceml/webhook/sms-status/<uuid>`.
- The provider's Message SID and the company are stored on the SMS tracker, so receipts
  can still be matched after Odoo deletes the sent SMS row.

### Which number sends

1. The number chosen in **Send From** in the composer.
2. With **Send From** empty, the company's Default SMS Number.

**Send From** is shown only to VoiceML users, when the current company has **Send SMS
via the Voice Provider** on, and it lists only that company's numbers that are not
ignored.

An explicit choice is never replaced. If the chosen number cannot send for the sending
company (it belongs to another company, or has been marked ignored since), the message
fails with "The number chosen in Send From cannot send for this company; choose one of
the company's own numbers that is not ignored." It is not sent from the default number
instead. A deleted chosen sender fails the message; an ignored or otherwise unusable
default counts as no usable sender rather than being silently substituted.

With no sender at all, or a base URL that is not `https`, the message fails with "Choose
a Default SMS Number and use an https base URL."

### Send failures

| Provider error code                  | Odoo failure type                    |
| ------------------------------------ | ------------------------------------ |
| 21211, 21614, 21265                  | Wrong number format                  |
| 21604                                | Missing number                       |
| HTTP 500, 502, 503, or no connection | Server error                         |
| Anything else                        | Unknown, with the provider's message |

Failed messages stay in Odoo's SMS queue with their reason and can be resent.

### Picture messages (MMS)

- **Composing.** Odoo's SMS composer has an **Attachments** picker for VoiceML users
  when **Send SMS via the Voice Provider** is on; the browser phone's conversation has a
  paperclip button for pictures and files. Panel files arrive as validated base64
  payloads, never as client file paths. Both paths accept at most ten files and 5 MB in
  total. Each file must be non-empty, of a supported type (JPEG, PNG, GIF, WebP, PDF,
  plain text, MP3, Ogg, WAV, MP4 or WebM), readable by the user and in the message's
  company. Active formats such as HTML and SVG are refused. The browser phone checks the
  size of the chosen files before it reads them: files that would take the message over
  5 MB are not attached, and those already attached stay.
- **Queued delivery.** An MMS is stored as outgoing `sms.sms` rows with immutable
  snapshots of its attachments and its originating company (the target message's record
  company, or the target record's company for a message-less mass send, otherwise the
  composer's company). It waits for Odoo's SMS queue/cron instead of being sent inside
  the composing transaction. This commits the attachment rows and signed media URLs
  before the provider fetches them; later edits to the sender's original upload do not
  affect the queued file. The composer's and panel's message logs are updated
  immediately; the provider request happens when the queue sends.
- **Sender capability.** Each synced number stores the provider's SMS and MMS
  capabilities. If a number has not been synced since the capability field existed, the
  first MMS send asks the provider and caches the answer. A sender without MMS fails
  with "This number cannot send picture messages."; it is never silently sent as
  text-only. Attachments for a company without **Send SMS via the Voice Provider** fail
  with "Attachments need Send SMS via the Voice Provider for this company." Media URLs
  cannot be signed without the company's API key; the message then fails with "Odoo's
  base URL must use https and the API key must be set."
- **Provider media URLs.** The provider receives one signed
  `/voiceml/media/<company_id>/<sms_uuid>/<attachment_id>?expires=…&token=…` URL per
  file. The HMAC-SHA256 token is bound to the company, SMS uuid, exact immutable
  snapshot and expiry (one hour). The public route rechecks the snapshot's SMS uuid,
  passive MIME type and 5 MB limit, streams it through Odoo's attachment stream with
  safe headers, and keeps serving it if the SMS row is cleaned up during that hour.
  Tampered, altered or expired URLs answer `404`. A scheduled job, **VoiceML: clean up
  expired detached SMS media**, runs every hour and deletes the snapshots of cleaned-up
  SMS rows once their URLs have expired.
- **Text-only SMS** has no attachment context or `MediaUrl` parameter and keeps the
  existing immediate/queued behavior.

## Delivery receipts

The provider posts each status change to the message's callback URL. The tracker is
bound to the uuid and company when Odoo queues the message, so an early callback can
bind the provider Message SID before the create response returns. A callback is ignored
when the SID belongs to another message, and repeat or backwards status callbacks do not
duplicate the message or downgrade a delivered notification.

A receipt sets the status of the message's SMS notification:

| Provider status                   | Notification status                                                                      |
| --------------------------------- | ---------------------------------------------------------------------------------------- |
| `queued`, `accepted`, `scheduled` | Ready to Send                                                                            |
| `sending`                         | Processing                                                                               |
| `sent`                            | Sent                                                                                     |
| `delivered`, `read`               | Delivered                                                                                |
| `canceled`                        | Cancelled                                                                                |
| `failed`, `undelivered`           | Bounced for Invalid destination, Not allowed or Rejected; otherwise Exception. See below |

| Error code                | Failure type        |
| ------------------------- | ------------------- |
| 30002                     | Expired             |
| 30003                     | Invalid destination |
| 30004                     | Rejected            |
| 30005                     | Invalid destination |
| 30006                     | Not allowed         |
| 30007                     | Rejected            |
| 30008                     | Not delivered       |
| other, with `undelivered` | Not delivered       |
| other, with `failed`      | Unknown             |

The provider's error message is kept as the failure reason.

### Receipts that were missed

A receipt can reach Odoo before the transaction that queues the message is committed;
the tracker is still invisible to the webhook, so the receipt matches nothing and is
lost. A scheduled job, **VoiceML: ask for missing SMS delivery receipts**, recovers
these:

- it runs every 10 minutes;
- it looks at sent messages that are still waiting for a receipt and are between 2
  minutes and 2 days old;
- it asks the provider for each message's status and applies it like a receipt;
- each message is asked for at most once an hour, the longest-waiting first, 50 per run.

A message older than two days that never got a receipt stays as it is.

## Receiving

Saving a number's routing sets its SMS URL to `/voiceml/webhook/sms`.

### Validation

A message is processed only when `MessageSid` has the right form and `From` is an E.164
number. Each message is stored once: its Message SID becomes the chatter message's
identifier, and a repeated delivery is ignored. Two deliveries of the same message that
arrive at the same moment are serialised with a database lock, so the second one waits,
sees the first and posts nothing.

### Inbound routing

The message is posted on the first of these that exists:

1. **The record of the last SMS sent to that number** from the same company, if the
   record still exists. This is what makes a reply land in the conversation it answers.
2. **A new record from the number's Inbound SMS configuration**, if the receiving number
   has a Target Model. The record gets the number's Default Values, the company, a link
   to the sender's contact when the sender is already a contact and the model has a
   contact field, and the name "SMS from _number_" unless the defaults set a name.
3. **The sender's contact**, matched by phone number.
4. **A new contact** named after the number.

### What is posted

- The body as escaped plain text, with the message type `sms`.
- The author is the matched contact, when there is one.
- Up to ten media files totalling 5 MB are downloaded before any contact or target
  record is created, then posted as native attachments on that target. Only the
  configured provider host and the exact current account/message/media path are fetched.
  Redirects must stay on that same resource, or lead to the provider's media host (with
  Twilio, its CDN `mms.twiliocdn.com`, which is fetched without the account's
  credentials); arbitrary links are never fetched.
- Images and passive document, audio and video formats are accepted with identity
  content encoding. Downloads stop at the remaining byte budget, including chunked
  responses. Unsupported, out-of-scope, empty or oversized items remain `https://`
  links.
- A temporary provider failure answers `503` before routing records are created, so the
  provider can retry without orphaning a contact or changing conversations. A repeated
  delivery after a committed post is ignored by Message SID and downloads nothing again.

Followers of the record are notified as for any chatter comment.

![A contact whose messages include texts and logged calls](images/contact.png)

## Conversations on the browser phone

The browser phone's **Messages** tab groups texts by number; see
[Messages](browser-phone.md#messages). For that, the module tags each SMS chatter
message with its number (`voiceml_sms_number` on `mail.message`):

- an inbound message with the sender's number, marked received (`voiceml_sms_inbound`),
  on whichever record the [inbound routing](#inbound-routing) posted it to;
- a sent message with the recipient's number, when its SMS notification is made, from
  the composer, a record's **Send SMS** or the panel alike. A message sent to several
  numbers is tagged with one of them.

<p>
  <img src="images/phone-messages.png" width="300" align="top" alt="The list of text conversations, one of them with unread texts">
  <img src="images/phone-conversation.png" width="300" align="top" alt="A text conversation with a contact">
</p>

A text sent from the panel is an ordinary SMS of the company, sent as described under
[Sending](#sending) with no **Send From**: through the provider, from the Default SMS
Number, when the company has **Send SMS via the Voice Provider** on. It is posted on the
record of the conversation's latest text, otherwise on the one contact with the number,
otherwise on a new contact named after the number. A reply from the panel to a lead's
conversation is therefore posted on the lead, and the next inbound text from that number
lands there too, by rule 1 of the inbound routing.

The upgrade to 19.0.2.8.0 puts the earlier texts in their conversations where it can
name the number: a text received through the connector's webhook takes its author's
phone, and a text sent takes the number of its SMS notification. Others stay in the
chatter of their records only.

### Configuring a number's Inbound SMS target

On the number, set **Target Model** to a model with a chatter, and optionally **Default
Values**, a Python dictionary literal:

```python
{'priority': '2', 'description': 'Created from an inbound SMS'}
```

Only stored fields of that model can be set, with plain values; a many2one takes an id.
Read-only computed fields, relational fields that hold several records, binary fields
and technical fields are refused when you save.

## Limits

- Picture messages carry at most ten supported files totalling 5 MB and require an
  MMS-capable sending number; MMS is queued before delivery. Text-only SMS is unchanged.
- One request per recipient, sent one after another.
- See [Known limitations](limitations.md#sms) for threading and record-creation
  behaviour worth knowing before you rely on it.

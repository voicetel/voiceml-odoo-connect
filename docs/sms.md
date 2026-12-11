# SMS

The module plugs into Odoo's standard SMS framework. Composing, templates, mass SMS, the
SMS queue and the resend action all work as usual; only the transport changes.

## Enabling

**Settings › VoiceML › SMS**

1. Switch on **Send SMS via VoiceML**.
2. Choose the **Default SMS Number**, one of the company's synced numbers.

The switch is per company. Companies without it keep whatever SMS provider they had,
including Odoo's own gateway or `sms_twilio` if that module is installed. When both this
switch and `sms_twilio`'s provider selection are set for a company, this module wins.

## Sending

- Each recipient is one REST request (`messages.create`) with the body, the sender and a
  status callback URL unique to that message: `/voiceml/webhook/sms-status/<uuid>`.
- The provider's Message SID and the company are stored on the SMS tracker, so receipts
  can still be matched after Odoo deletes the sent SMS row.

### Which number sends

1. The number chosen in **Send From** in the composer, if it belongs to the sending
   company.
2. Otherwise the company's Default SMS Number.

With no usable sender, or a base URL that is not `https`, the message fails with "Choose
a default VoiceML number and use an https base URL."

### Send failures

| Provider error code                  | Odoo failure type                    |
| ------------------------------------ | ------------------------------------ |
| 21211, 21614, 21265                  | Wrong number format                  |
| 21604                                | Missing number                       |
| HTTP 500, 502, 503, or no connection | Server error                         |
| Anything else                        | Unknown, with the provider's message |

Failed messages stay in Odoo's SMS queue with their reason and can be resent.

## Delivery receipts

The provider posts each status change to the message's callback URL. The callback is
applied only when the uuid, the company and the Message SID all match.

| Provider status                   | Odoo state       |
| --------------------------------- | ---------------- |
| `queued`, `accepted`, `scheduled` | Outgoing         |
| `sending`                         | Processing       |
| `sent`                            | Pending          |
| `delivered`, `read`               | Sent             |
| `canceled`                        | Canceled         |
| `failed`, `undelivered`           | Error, see below |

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

## Receiving

Saving a number's routing sets its SMS URL to `/voiceml/webhook/sms`.

### Validation

A message is processed only when `MessageSid` has the right form and `From` is an E.164
number. Each message is stored once: its Message SID becomes the chatter message's
identifier, and a repeated delivery is ignored.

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
- Up to ten media attachments as `https://` links. Media is never downloaded.

Followers of the record are notified as for any chatter comment.

### Configuring a number's Inbound SMS target

On the number, set **Target Model** to a model with a chatter, and optionally **Default
Values**, a Python dictionary literal:

```python
{'priority': '2', 'description': 'Created from an inbound SMS'}
```

Only stored, non-computed fields of that model can be set, with plain values; relational
fields that hold several records, binary fields and technical fields are refused when
you save.

## Limits

- Text only when sending; no outbound media.
- One request per recipient, sent one after another.
- See [Known limitations](limitations.md#sms) for threading and record-creation
  behaviour worth knowing before you rely on it.

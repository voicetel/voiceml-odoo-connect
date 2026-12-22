# Getting started

For a new administrator with a fresh Odoo and a VoiceTel or Twilio account. Before:
[Installation](installation.md). Next: [Configuration](configuration.md), or
[Upgrading](upgrading.md) for an existing installation.

By the end you have one inbound call ringing a real phone, and one call placed from the
browser, with a check after each step. When a check fails, stop and look at
[Troubleshooting](troubleshooting.md).

## What you need

- Odoo 19 or 20 Community, with the connector installed (see
  [Installation](installation.md)).
- An account with VoiceTel or Twilio, with at least one phone number on it.
- A phone you can answer, and about fifteen minutes.

## 1. Install, and see the icon

Install `voiceml_connector`, and `voiceml_crm` if you use CRM. On a Twilio company,
install `voiceml_twilio_phone` as well.

Under **Settings › Users**, open your own user and set **VoiceML** to **User**, then
reload the page.

**Check:** the phone icon appears at the top right of the web client, and **Settings ›
VoiceML** shows the Account block. The icon opens the panel, where **Practice** works
with no account at all: a simulated phone for training.

## 2. Make Odoo reachable

The provider must be able to POST to Odoo. Follow
[Make Odoo reachable](installation.md#make-odoo-reachable): a public `https://` address,
`web.base.url` set to exactly that address and frozen, a proxy that passes the path and
the query string unchanged, and one database, or a `dbfilter` that selects it.

**Check:**

```bash
curl -i -X POST https://<your-odoo>/voiceml/webhook/number
```

An empty **403** is the right answer: the route exists and refused an unsigned request.
A **404** means the request reached another database, or the module is not installed in
it.

## 3. Enter the account

Under **Settings › VoiceML › Account**, choose the provider, then enter the account's
**VoiceML Account SID** and **API Key** (the Auth Token on Twilio) and save. Only a
system administrator can open that page.

**Check:** press **Get Balance**, and the account's balance appears.

## 4. Sync the account

Press **Sync Account**. It registers the apps, reads the account's numbers and caller
IDs, and loads its SIP configuration.

**Check:** your numbers are listed under **VoiceML › Configuration › Numbers**.

## 5. Choose a caller ID

Under **VoiceML › Configuration › Caller IDs**, open the number calls should come from
and press **Make Default**. Without a default, or a user's own validated **Outgoing
Caller ID**, an outgoing call has nothing to present.

**Check:** the row for that number in the list has **Default** ticked.

## 6. Give yourself a phone

On your own user's **VoiceML** tab, set **VoiceML Phone** in international form, such as
`+15551234567`. Leave **Screen Calls** on for now. You can set your own under **My
Preferences › VoiceML**; setting another user's takes the right to edit users.

**Check:** the number saves without an error. A number not in international form is
refused with "Use an E.164 number, such as +15005550006."

## 7. Route the number

Under **VoiceML › Configuration › Numbers**, open your number, set **Ring User** to
yourself, and save. Saving pushes the number's voice, status and SMS URLs to the
provider.

**Check:** no error is shown, and the number's form shows you as its destination.

## 8. Call it

Call that number from another phone. Your phone rings, and you hear "Call from _number_.
Press 1 to accept.": that is call screening, which stops a mobile's own voicemail from
taking the call. Press 1.

**Check:** you are connected, and the call is in **VoiceML › Calls** with a final status
and a duration, against the contact when the number matches one.

## 9. And a call from the browser

Follow [Setting up the browser phone](configuration.md#setting-it-up-in-order): create a
signing key on the account, enter it, switch on **Browser Phone**, press **Route Browser
Calls to Odoo**, and tick **Ring Browser Phone** on your user. Then reload, allow the
microphone, and call your **VoiceML Phone** number from the panel.

**Check:** the panel's status line shows **Ready** and **VoiceML › Calls** lists the
call. Open the audio view with the sliders button (tooltip "Audio devices and phone
checks"). Under **Call check**, **Check calls** is shown on both providers once signed
in and not in Practice, and it passes.

## Next

- [Users and their phones](configuration.md#3-users), and
  [each number's destination](configuration.md#4-numbers): a ring group, a queue, a
  spoken menu, an app or an AI agent
- [Texts and picture messages](sms.md)
- [AI voice agents](ai-agents.md)
- [SIP: domains, extensions and trunks](sip.md)
- [Things to decide before going live](security.md#things-to-decide-before-going-live)

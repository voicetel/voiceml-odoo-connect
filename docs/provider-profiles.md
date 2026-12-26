# Provider profiles

For the administrator choosing a provider, and for the developer adding a difference.
Before: [Configuration](configuration.md#1-account). Next:
[Installation](installation.md) and [Known limitations](limitations.md).

The module and the relay are written to one contract: Twilio's documented TwiML, REST
API and ConversationRelay protocol. VoiceTel's VoiceML service implements the same
contract. Where the two providers differ today, the difference is a value in one file,
not a branch in the call paths.

The two providers are companies, and each has a profile: the profile `voiceml` is
VoiceTel's VoiceML service, and the profile `twilio` is Twilio. VoiceML and TwiML are
the markup languages the two speak. The keys `voiceml` and `twilio` are technical names,
as is the `voiceml` Python package; on this page "the VoiceML profile" and "the Twilio
profile" mean those two keys.

The provider names themselves do appear outside that file, in three places: the **Voice
Provider** selection in the settings, the schema that checks the file, and the choice of
the RTC SDK the [browser phone](browser-phone.md) loads. Outside the connector and the
relay, one optional add-on exists for one provider only: `voiceml_twilio_phone`, which
carries Twilio's Voice JavaScript SDK.

## The file

`voiceml_connector/data/provider_profiles.json`:

```json
{
  "voiceml": {
    "api_host": "voiceml.voicetel.com",
    "voice_host": "voiceml.voicetel.com",
    "relay_attributes": [
      "url",
      "voice",
      "language",
      "welcomeGreeting",
      "interruptible",
      "speechTimeout",
      "applicationReconnect",
      "ttsProvider",
      "transcriptionProvider"
    ],
    "provider_attributes": "per_call",
    "send_digits": true,
    "language_switch": true,
    "recording_beep": true,
    "video_calls": true,
    "sip_devices": true,
    "media_hosts": []
  },
  "twilio": {
    "api_host": "api.twilio.com",
    "voice_host": "voice.twilio.com",
    "relay_attributes": "*",
    "provider_attributes": "per_call",
    "send_digits": true,
    "language_switch": true,
    "recording_beep": false,
    "video_calls": false,
    "sip_devices": false,
    "media_hosts": ["mms.twiliocdn.com"]
  }
}
```

It is checked against `provider_profiles.schema.json` when the module is loaded. The
schema requires both profiles and all ten keys in each, and allows no others. If the
file is missing or invalid, every operation that needs a profile fails with "The voice
provider profile is invalid, calls are blocked", naming the problem. Nothing guesses a
default.

## The keys

| Key                   | Values                             | Effect                                                                                                                                                                                                                                                                                                                                           |
| --------------------- | ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `api_host`            | A bare hostname                    | The default **API Host** when the provider is selected                                                                                                                                                                                                                                                                                           |
| `voice_host`          | A bare hostname                    | The host of the v1 Voice resources: IP records and their domain mappings, connection policies and their targets, and BYOC trunks. Used while the company keeps the profile's API Host; another API Host serves everything itself                                                                                                                 |
| `relay_attributes`    | `"*"` or a list of attribute names | An allow-list of `<ConversationRelay>` attributes. `"*"`: every attribute the agent sets is sent. A list: only the named attributes are sent. **Interruptible** and **Speech Timeout** are shown when their attribute is honoured and hidden otherwise.                                                                                          |
| `provider_attributes` | `"account"` or `"per_call"`        | `per_call`: the agent form shows **TTS Provider** and **Transcription Provider**, and the markup carries `ttsProvider` and `transcriptionProvider` (if `relay_attributes` allows them). `account`: the account's own speech providers apply.                                                                                                     |
| `send_digits`         | boolean                            | Whether the `press_keys` tool exists and the relay may send `sendDigits`                                                                                                                                                                                                                                                                         |
| `language_switch`     | boolean                            | Whether the `switch_language` tool exists and the relay may send `language`                                                                                                                                                                                                                                                                      |
| `recording_beep`      | boolean                            | Whether a recording the browser phone starts may ask the provider for a tone (`PlayBeep=true`), when the company's **Tone When Recording Starts** is on. The setting is shown under both profiles                                                                                                                                                |
| `video_calls`         | boolean                            | Whether the provider joins the two browsers of a call directly when the TwiML asks for it, which a [video call between colleagues](browser-phone.md#video-calls) needs. Other providers show no **Video call** button                                                                                                                            |
| `sip_devices`         | boolean                            | Whether the provider's SIP domains have settings for the devices registered on them, and say which devices are registered. Where they do not, those fields are hidden and never sent, and a call from an extension is taken only into a domain without an IP access list for calls. Extensions are rung and called either way. See [SIP](sip.md) |
| `media_hosts`         | A list of bare hostnames           | Hosts a provider's inbound media resource may redirect to (Twilio: its CDN). Such a host is fetched once over https without the account's credentials; any other redirect is refused. See [SMS](sms.md)                                                                                                                                          |

Only `url`, `dtmfDetection` and the `<Connect>` action are emitted whatever the profile
says. `language`, `voice` and `welcomeGreeting` are emitted under the VoiceML profile
because its list names them; removing one from the list would stop it being sent. Both
shipped profiles allow `applicationReconnect`; removing it from the VoiceML list
disables provider reconnect for that profile.

## What each profile changes

| Behaviour                                        | VoiceML profile        | Twilio profile   |
| ------------------------------------------------ | ---------------------- | ---------------- |
| Default API host                                 | `voiceml.voicetel.com` | `api.twilio.com` |
| `interruptible`, `speechTimeout` on the agent    | Shown, sent            | Shown, sent      |
| `ttsProvider`, `transcriptionProvider` per agent | Shown, sent            | Shown, sent      |
| `press_keys` tool                                | Available              | Available        |
| `switch_language` tool                           | Available              | Available        |
| Tone when a browser recording starts             | `PlayBeep=true` sent   | Not sent         |

One difference is not in the file: the RTC SDK the browser phone runs is chosen by the
provider name, not by a profile key. Under `voiceml` it is the VoiceML RTC SDK, which
the connector ships; under `twilio` it is Twilio's Voice JavaScript SDK, which the
optional `voiceml_twilio_phone` add-on ships. A Twilio company without the add-on has no
browser phone. Both SDKs have the same `Device` and `Call` API and accept the same
access token, so only one other thing about the browser phone depends on the provider:
hold. The VoiceML RTC SDK holds a call in the call itself (`call.hold()`); with Twilio's
SDK, which has no hold, Odoo moves the other party to a hold queue. The panel chooses by
the SDK, not by a profile key.

Everything else is identical: the routes, the markup, the REST calls, the signature
check, SMS, recordings, recorded-call analysis, the relay protocol, and the browser
phone's token, call tickets, call log, transfer and recording.

## How the profile reaches the relay

The relay keeps no copy. `voiceml_relay_start` returns the active profile with each
session, and the relay sends `sendDigits` or `language` only when that profile's flag is
true. The tools behind them are also absent from the list the model is offered.

## Switching provider

1. In **Settings › VoiceML**, change **Voice Provider** and, in the same save, enter
   that provider's Account SID and key. The API Host changes with it. On Twilio the key
   is the Auth Token, because webhooks are signed with it. Only a system administrator
   can change the provider or the API host.
2. A new provider saved with the old account's SID and key is refused ("Enter the
   Account SID and API key of the new voice provider with it."): the next request, a
   scheduled job's within minutes, would send them to the other company's host.
3. Press **Sync Account**. Numbers, apps and caller IDs from the new account replace the
   old ones.
4. Route the numbers again and review each agent: an agent with `press_keys` or
   `switch_language` enabled cannot be saved while the profile does not allow that tool.
5. For the browser phone, enter a signing key and a TwiML App of the new account under
   **Settings › VoiceML › Browser Phone** and press **Route Browser Calls to Odoo**; see
   [Configuration](configuration.md#7-the-browser-phone). On Twilio, install
   `voiceml_twilio_phone` as well.

The `voiceml` SDK speaks to both providers: the same REST paths, HTTP Basic
authentication with the Account SID and key, and the same signature scheme.

## Changing a profile

Edit the JSON file when a provider gains or loses a capability, then restart Odoo; the
file is read once, when the module is imported. Keep the schema file in step if you add
a key: the schema lists the keys of each profile and refuses unknown ones. The test
suite runs once per profile (see
[Development](development.md#2-running-the-odoo-tests)), so a change is exercised under
both.

## Where the providers are known to differ

The profile records differences in _configuration_. A difference in _behaviour_ is
recorded as a parity gap with the provider, and the code stays on the documented
contract.

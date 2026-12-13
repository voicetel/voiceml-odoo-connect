# Provider profiles

The module and the relay are written to one contract: Twilio's documented TwiML, REST
API and ConversationRelay protocol. VoiceML implements the same contract. Where the two
providers differ today, the difference is a value in one file, not a branch in the call
paths.

The provider names themselves do appear outside that file, in three places: the **Voice
Provider** selection in the settings, the schema that checks the file, and the logging
of browser calls, which is done on the VoiceML provider only. Outside the connector and
the relay, two optional add-ons exist for one provider only: the
[Twilio browser phone](twilio-browser-phone.md).

## The file

`voiceml_connector/data/provider_profiles.json`:

```json
{
  "voiceml": {
    "api_host": "voiceml.voicetel.com",
    "sip_wss_port": 8443,
    "relay_attributes": ["url", "voice", "language", "welcomeGreeting"],
    "provider_attributes": "account",
    "send_digits": false,
    "language_switch": false
  },
  "twilio": {
    "api_host": "api.twilio.com",
    "sip_wss_port": 443,
    "relay_attributes": "*",
    "provider_attributes": "per_call",
    "send_digits": true,
    "language_switch": true
  }
}
```

It is checked against `provider_profiles.schema.json` when the module is loaded. The
schema requires both profiles and all six keys in each, and allows no others. If the
file is missing or invalid, every operation that needs a profile fails with "The VoiceML
provider profile is invalid, calls are blocked", naming the problem. Nothing guesses a
default.

## The keys

| Key                   | Values                             | Effect                                                                                                                                                                                                                                          |
| --------------------- | ---------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `api_host`            | A bare hostname                    | The default **API Host** when the provider is selected                                                                                                                                                                                          |
| `sip_wss_port`        | An integer, 1 to 65535             | The port the browser phone's secure WebSocket connects to on the SIP domain. With 443 the address is `wss://<domain>`; with any other port, `wss://<domain>:<port>`.                                                                            |
| `relay_attributes`    | `"*"` or a list of attribute names | An allow-list of `<ConversationRelay>` attributes. `"*"`: every attribute the agent sets is sent, and the agent form shows **Interruptible** and **Speech Timeout**. A list: only the named attributes are sent, and the two fields are hidden. |
| `provider_attributes` | `"account"` or `"per_call"`        | `per_call`: the agent form shows **TTS Provider** and **Transcription Provider**, and the markup carries `ttsProvider` and `transcriptionProvider` (if `relay_attributes` allows them). `account`: the account's own speech providers apply.    |
| `send_digits`         | boolean                            | Whether the `press_keys` tool exists and the relay may send `sendDigits`                                                                                                                                                                        |
| `language_switch`     | boolean                            | Whether the `switch_language` tool exists and the relay may send `language`                                                                                                                                                                     |

Only `url`, `dtmfDetection` and the `<Connect>` action are emitted whatever the profile
says. `language`, `voice` and `welcomeGreeting` are emitted under the VoiceML profile
because its list names them; removing one from the list would stop it being sent.

## What each profile changes

| Behaviour                                        | VoiceML profile        | Twilio profile   |
| ------------------------------------------------ | ---------------------- | ---------------- |
| Default API host                                 | `voiceml.voicetel.com` | `api.twilio.com` |
| Browser phone's WebSocket port                   | 8443                   | 443              |
| `interruptible`, `speechTimeout` on the agent    | Hidden, not sent       | Shown, sent      |
| `ttsProvider`, `transcriptionProvider` per agent | Hidden, not sent       | Shown, sent      |
| `press_keys` tool                                | Not available          | Available        |
| `switch_language` tool                           | Not available          | Available        |

Two differences are not in the file. Calls placed from the SIP browser phone are added
to the call log on the VoiceML provider only. And the SIP browser phone cannot register
on Twilio: there, the optional `voiceml_twilio_phone` and `voiceml_twilio_inbound`
add-ons put the same phone panel on Twilio's Voice JavaScript SDK.

Everything else is identical: the routes, the markup, the REST calls, the signature
check, SMS, recordings, recorded-call analysis, the relay protocol.

## How the profile reaches the relay

The relay keeps no copy. `voiceml_relay_start` returns the active profile with each
session, and the relay sends `sendDigits` or `language` only when that profile's flag is
true. The tools behind them are also absent from the list the model is offered.

## Switching provider

1. In **Settings › VoiceML**, change **Voice Provider**. The API Host changes with it.
   Only a system administrator can change the provider or the API host.
2. Enter that provider's Account SID and key. On Twilio the key is the Auth Token,
   because webhooks are signed with it.
3. Press **Sync Account**. Numbers, apps, caller IDs and SIP records from the new
   account replace the old ones.
4. Route the numbers again and review each agent: an agent with `press_keys` or
   `switch_language` enabled cannot be saved while the profile does not allow that tool.
5. Map the new account's extensions to users, press **Rotate Password** on each, and
   press **Route Calls** on each SIP domain.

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

The profile records differences in _configuration_. A difference in _behaviour_ found
during live testing is recorded as a parity gap with the provider, and the code stays on
the documented contract.

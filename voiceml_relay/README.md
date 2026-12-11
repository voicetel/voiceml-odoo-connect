# voiceml-relay

The WebSocket service that VoiceML's `<Connect><ConversationRelay>` connects to. It
streams replies from an OpenAI-compatible chat model and runs the agent's tools through
the `voiceml_connector` Odoo module's JSON-2 API. It keeps no state beyond live
sessions: when the socket closes it delivers the transcript, summary and outcome back to
Odoo and forgets the call.

## Configuration

Everything comes from the environment:

| Variable                | Default          | Meaning                                             |
| ----------------------- | ---------------- | --------------------------------------------------- |
| `RELAY_BIND`            | `127.0.0.1:8765` | `host:port` to bind (the image sets `0.0.0.0:8765`) |
| `RELAY_ODOO_URL`        | —                | `http(s)://` origin of the Odoo instance            |
| `RELAY_ODOO_DB`         | —                | Odoo database name                                  |
| `RELAY_ODOO_API_KEY`    | —                | rpc bearer key minted for the relay user            |
| `RELAY_MAX_SESSIONS`    | `100`            | concurrent live sessions before 503                 |
| `RELAY_IDLE_TIMEOUT`    | `60`             | seconds without input before the call ends          |
| `RELAY_MAX_FRAME_BYTES` | `65536`          | largest accepted WebSocket frame                    |
| `RELAY_TIMEOUT`         | `20`             | seconds for one Odoo or model request               |

The Odoo URL must be an origin (scheme + host, no path). The API key is minted inside
Odoo for the `user_voiceml_relay` technical user:

```python
relay = env.ref("voiceml_connector.user_voiceml_relay")
key = env(user=relay.id, su=True)["res.users.apikeys"]._generate(
    scope="rpc", name="relay", expiration_date=None
)
env.cr.commit()
print(key)
```

## Endpoints

- `GET /health` answers `200 ok` for liveness probes.
- `GET /ws/<company_id>` upgrades a ConversationRelay session. Every handshake is
  refused (404 for any other path, 503 over the session cap, 403 on a missing or bad
  signature) unless Odoo's `voiceml_relay_verify` confirms the `X-Twilio-Signature`
  against the company's API key. The key never leaves Odoo.

## Deploy

`compose.yaml` at the repository root runs Odoo, PostgreSQL and the relay together.
Standalone:

```
pip install . && RELAY_BIND=0.0.0.0:8765 RELAY_ODOO_URL=... \
  RELAY_ODOO_DB=... RELAY_ODOO_API_KEY=... voiceml-relay
```

The Dockerfile exposes 8765 and carries a `HEALTHCHECK` against `/health`.

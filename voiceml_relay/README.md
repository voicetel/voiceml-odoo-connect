# voiceml-relay

The WebSocket service that [VoiceML](https://voicetel.com/voiceml/)'s
`<Connect><ConversationRelay>` connects to. It streams replies from an OpenAI-compatible
chat model and runs the agent's tools through the `voiceml_connector` Odoo module's
JSON-2 API. It keeps no state beyond live sessions: when the socket closes it delivers
the transcript, summary and outcome back to Odoo and forgets the call. With
`applicationReconnect="true"`, a reconnect with the same provider `sessionId` restores
the conversation from the relay's in-process session or Odoo's checkpoint; see
[The relay service](../docs/relay.md).

Every WebSocket is a session with an id of its own, sent to Odoo with each request in
the request's `context` (`voiceml_relay_session`). Odoo lets one session at a time hold
a call: a second start for the same call is refused, and that socket is closed with
code 1000. A socket the provider closes with code 1000 ends the call as `completed`; one
that is lost in another way, or closed because the relay is stopping, is reported as
`disconnected`, after which the provider may connect again. A connector from before
these sessions skips the id and is told `error` instead of `disconnected`.

A reconnect also sends the provider session id (`voiceml_relay_provider_session`), its
connection type (`voiceml_relay_connection_type`) and attempt number
(`voiceml_relay_reconnect_attempt`) in the request context. Odoo uses them to hand the
call to the reconnecting socket; the relay uses the provider session id to restore the
right conversation.

## Configuration

Everything comes from the environment:

| Variable                | Default          | Meaning                                             |
| ----------------------- | ---------------- | --------------------------------------------------- |
| `RELAY_BIND`            | `127.0.0.1:8765` | `host:port` to bind (the image sets `0.0.0.0:8765`) |
| `RELAY_ODOO_URL`        | —                | `http(s)://` origin of the Odoo instance            |
| `RELAY_ODOO_DB`         | empty            | Odoo database name; optional                        |
| `RELAY_ODOO_API_KEY`    | —                | rpc bearer key minted for the relay user            |
| `RELAY_TRUSTED_PROXY`   | empty            | TLS proxy IP whose single `X-Real-IP` is trusted    |
| `RELAY_MAX_SESSIONS`    | `100`            | live calls and verified upgrades before 503         |
| `RELAY_IDLE_TIMEOUT`    | `60`             | seconds without input before the call ends          |
| `RELAY_MAX_FRAME_BYTES` | `65536`          | largest accepted WebSocket frame                    |
| `RELAY_TIMEOUT`         | `20`             | seconds for each network phase of a request         |

`RELAY_ODOO_URL` and `RELAY_ODOO_API_KEY` are required. The Odoo URL must be an origin
(scheme + host, no path, query string or fragment). `RELAY_ODOO_DB` is only needed when
the Odoo server hosts more than one database. An IPv6 bind address is written in
brackets, `[::1]:8765`. The numbers must be finite: sessions 1 to 100000, idle timeout 1
to 3600 seconds, frame size 1024 bytes to 16 MiB, timeout 1 to 300 seconds. A value
outside its range stops the relay at start with exit status 2.

`RELAY_TIMEOUT` is a network timeout applied to each phase of a request to Odoo or the
model (connecting, sending, waiting for the next bytes), not to the whole request: a
model that keeps sending is not cut off by it. A turn is bounded as well by the call's
own limits: it ends when the agent's maximum call duration is reached, and after 120
seconds at the latest.

Model responses are also bounded while they are read, before they are concatenated: one
SSE event may hold at most 256 lines and 65,536 raw bytes (including line breaks), reply
text at most 32,768 characters and 65,536 UTF-8 bytes, and a reply at most 16 tool
calls, 512 bytes of tool name, 256 bytes of tool call id, 16,384 UTF-8 bytes of
arguments per call and 65,536 UTF-8 bytes of arguments across calls. Exceeding any of
these limits aborts the model response, ends the call with a bounded model error, and
releases the session slot. The non-streamed call summary accepts at most 262,144 bytes
of JSON response; a larger or unreadable summary is treated as empty.

The API key is minted inside Odoo for the `user_voiceml_relay` technical user:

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
- `GET /ws/<company_id>` upgrades a ConversationRelay session. The URL may carry the
  call's secret as `?t=<64 hex>`; Odoo refuses a session whose secret is not the call's.
  Keep that query out of the proxy's access log. Every handshake is refused (404 for any
  other path, 503 over the session cap, 403 on a missing, repeated or bad signature or a
  missing or repeated `Host` header) unless Odoo's `voiceml_relay_verify` confirms the
  `X-Twilio-Signature` against the company's API key. The key never leaves Odoo.
  Signature verification uses its own bounded, rate-limited pool: overload returns 429
  or 503 without reserving a call slot, and only a verified handshake reserves one
  before the upgrade. A verification that failed in transport, other than by a timeout,
  is tried once more, under the same deadline, and is cancelled if the connection
  closes.

  Put connection and request limits on `/ws/` at the TLS proxy as well. The proxy must
  set `Host` and pass `/ws/` through unchanged, and may send one `X-Real-IP` header; set
  `RELAY_TRUSTED_PROXY` to that proxy's transport address to use it for per-source
  limits. Headers from any other peer, repeated or malformed headers, and
  `X-Forwarded-For` are ignored.

## Deploy

`compose.yaml` at the repository root runs Odoo, PostgreSQL and the relay together.
Standalone:

```
pip install .
# Put secrets in a root-only environment file, not on the command line:
#   install -m 600 /dev/null /etc/voiceml-relay.env
#   echo 'RELAY_ODOO_API_KEY=<key>' >> /etc/voiceml-relay.env
set -a; . /etc/voiceml-relay.env; set +a
RELAY_BIND=0.0.0.0:8765 RELAY_ODOO_URL=... voiceml-relay
```

WARNING: Do not pass `RELAY_ODOO_API_KEY` directly on the command line — it persists in
shell history and is visible in `docker inspect` and `ps` output. Use a root-only
environment file (mode 600) or a Docker secret instead.

The Dockerfile exposes 8765 and carries a `HEALTHCHECK` against `/health`. The check
asks the address in `RELAY_BIND`, or the loopback address when that is `0.0.0.0` or
`[::]`, so a different bind needs no other change than publishing its port.

# The relay service

`voiceml_relay` is the WebSocket endpoint that `<Connect><ConversationRelay>` connects
to. It is a single asyncio process built on `websockets` and `httpx`. It keeps no state
beyond the sessions it is serving: when a socket closes it delivers the transcript to
Odoo and forgets the call.

## Configuration

Everything comes from environment variables. The process exits with status 2 and a
message naming every problem when they are invalid.

| Variable                | Default          | Meaning                                                                                        |
| ----------------------- | ---------------- | ---------------------------------------------------------------------------------------------- |
| `RELAY_BIND`            | `127.0.0.1:8765` | `host:port` to listen on                                                                       |
| `RELAY_ODOO_URL`        | required         | Origin of the Odoo instance: scheme and host, no path. `http` or `https`.                      |
| `RELAY_ODOO_DB`         | empty            | Odoo database name, sent as `X-Odoo-Database`. Needed when Odoo serves more than one database. |
| `RELAY_ODOO_API_KEY`    | required         | API key of the relay technical user                                                            |
| `RELAY_MAX_SESSIONS`    | `100`            | Concurrent sessions; further handshakes get `503`. At least 1.                                 |
| `RELAY_IDLE_TIMEOUT`    | `60`             | Seconds without input before the agent ends the call. At least 1.                              |
| `RELAY_MAX_FRAME_BYTES` | `65536`          | Largest WebSocket frame accepted. At least 1,024.                                              |
| `RELAY_TIMEOUT`         | `20`             | Seconds allowed for one request to Odoo or to the language model. At least 1.                  |

The Docker image sets `RELAY_BIND` to `0.0.0.0:8765`.

The language model's URL, model name and key are not configured here. Odoo sends them
for each session, from the company's settings.

## Endpoints

| Request                | Answer                                             |
| ---------------------- | -------------------------------------------------- |
| `GET /health`          | `200`, body `ok`. For liveness probes.             |
| `GET /ws/<company_id>` | WebSocket upgrade, after the handshake check below |
| Any other path         | `404`                                              |

### Handshake check

Before it accepts an upgrade, the relay:

1. answers `503` if the session cap is reached;
2. answers `403` at once if `X-Twilio-Signature` is missing or cannot be a signature (it
   must be 28 Base64 characters);
3. rebuilds the URL as `wss://<Host header><path>`;
4. calls Odoo's `voiceml_relay_verify` with the company id, that URL and the signature;
5. answers `403` if Odoo says no, `503` if Odoo cannot be reached.

Odoo accepts only the exact URL `<company relay URL>/ws/<company id>` with a valid
signature. The account's API key stays in Odoo.

## Session lifecycle

```mermaid
stateDiagram-v2
    [*] --> WaitingForSetup: socket accepted
    WaitingForSetup --> Live: setup with a known Call SID
    WaitingForSetup --> [*]: no setup within the idle timeout, or Odoo refuses the call
    Live --> Live: prompt, dtmf, interrupt
    Live --> Ending: tool ends or transfers, a limit, a model error
    Live --> Finishing: socket closed
    Ending --> Finishing: farewell and end sent
    Finishing --> [*]: summary, then voiceml_relay_finish
```

### Messages from the provider

| Type        | Fields used               | Handling                                                                                                                                  |
| ----------- | ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `setup`     | `callSid`                 | Calls `voiceml_relay_start`. A malformed or unknown Call SID closes the socket.                                                           |
| `prompt`    | `voicePrompt`, `last`     | With `last: true`, a caller turn. Interim transcripts are ignored.                                                                        |
| `dtmf`      | `digit`                   | A caller turn reading "(caller pressed N)"                                                                                                |
| `interrupt` | `utteranceUntilInterrupt` | Cuts the reply to what the caller heard: cancels it if it is still being generated, shortens it in the history if it was already complete |
| `info`      | `name`, `description`     | Logged                                                                                                                                    |
| `error`     | `description`             | Logged as a warning                                                                                                                       |
| other       |                           | Ignored                                                                                                                                   |

A frame that is not a JSON object with a string `type` counts as malformed. Ten
malformed frames in a row end the session. A frame larger than `RELAY_MAX_FRAME_BYTES`
closes the connection.

### Messages to the provider

| Type         | When                                                                                                                  |
| ------------ | --------------------------------------------------------------------------------------------------------------------- |
| `text`       | Each piece of the model's reply, with `last: false`; the final piece carries `last: true`                             |
| `sendDigits` | The `press_keys` tool, when the profile allows it                                                                     |
| `language`   | The `switch_language` tool, when the profile allows it; sets both `ttsLanguage` and `transcriptionLanguage`           |
| `end`        | The session is over. `handoffData` is a JSON string: `{"action": "hangup"}` or `{"action": "transfer", "user_id": N}` |

The relay does not say goodbye itself. After `end`, Odoo's `<Connect>` action answers
with the goodbye, so it is spoken once and in full. Only after a language model failure
does the relay first send "I am sorry, something went wrong. Please call again later."

### A caller turn

1. Check the turn and duration limits; past either, say goodbye and end.
2. Append the caller's text to the history and the transcript.
3. Stream `/chat/completions` with the enabled tools.
4. Forward text as it arrives. One piece is held back so the last one can be marked
   `last: true`.
5. If the reply contains tool calls, validate each against its schema, call
   `voiceml_relay_tool`, append the result, and go back to step 3. After three rounds
   the next request offers no tools.
6. Trim the history to the last 24 messages, cutting at a caller turn.

Turns are handled one at a time. Input that arrives during a turn waits for it.

### Finishing

When the session ends for any reason, the relay:

1. asks the model for a summary of at most two sentences (one non-streaming request, 120
   tokens). A failure gives an empty summary.
2. calls `voiceml_relay_finish` with the transcript (the last 200,000 characters), the
   summary and the outcome. This call is retried up to four times, waiting 0.5, 1 and 2
   seconds, on connection errors and on HTTP 408, 429 and 5xx.
3. logs `finish_failed` at error level if Odoo still refuses. The transcript is then
   lost.

## The language model

Any endpoint that implements OpenAI's chat completions API works.

- Streaming requests send `model`, `messages`, `stream: true` and, when the agent has
  tools, `tools` in function-calling form.
- The response must be server-sent events ending with `data: [DONE]`.
- Text deltas and tool-call deltas are both supported; tool-call arguments may arrive in
  pieces.
- The summary request sends `max_tokens`.

## Logging

One JSON object per line on standard error:

```json
{
  "ts": 1797000568.624,
  "level": "WARNING",
  "event": "handshake_refused",
  "company_id": 1
}
```

Session events carry `call_sid` and `company_id`. Prompts, transcripts and keys are
never logged.

| Event                | Level   | Meaning                                               |
| -------------------- | ------- | ----------------------------------------------------- |
| `listening`          | info    | The server started                                    |
| `session_started`    | info    | Setup accepted; lists the tool names                  |
| `session_finished`   | info    | Outcome and number of turns                           |
| `info`               | info    | An `info` message from the provider                   |
| `handshake_refused`  | warning | A handshake failed the signature check                |
| `start_refused`      | warning | Odoo refused `voiceml_relay_start`                    |
| `tool_refused`       | warning | Odoo refused a tool call                              |
| `odoo_retry`         | warning | A retry of `voiceml_relay_finish`                     |
| `socket_closed`      | warning | The socket closed with a code other than 1000 or 1001 |
| `malformed_frames`   | warning | Ten malformed frames in a row                         |
| `error`              | warning | An `error` message from the provider                  |
| `verify_unavailable` | error   | Odoo could not be reached during a handshake          |
| `model_error`        | error   | The language model request failed                     |
| `finish_failed`      | error   | The transcript could not be delivered                 |

## Operating it

- **TLS.** The relay serves plain WebSocket; terminate TLS in front of it. See
  [TLS and the reverse proxy](installation.md#tls-and-the-reverse-proxy).
- **Scaling.** Sessions are independent and hold no shared state, so several relay
  processes can sit behind one load balancer. A WebSocket stays on the process that
  accepted it.
- **Capacity.** One process handles `RELAY_MAX_SESSIONS` calls. The measured time from a
  caller's final prompt to the first token sent, excluding the model's own latency, is a
  few tens of milliseconds at 100 concurrent sessions.
- **Restarts.** On `SIGTERM` or `SIGINT` the relay closes every socket and waits for
  each session to deliver its transcript before it exits. Give the process a stop
  timeout of at least 30 seconds. A process that is killed outright loses the
  transcripts of the calls it was serving.
- **Odoo outages.** New handshakes are refused with `503` while Odoo is down. Live calls
  continue to talk; tools fail and the model is told so.
- **Key rotation.** Mint a new key, restart the relay with it, then delete the old key
  on the relay user.

## Running the tests

```bash
cd voiceml_relay
pip install -e '.[test]'
pytest --cov
mypy
```

The tests start a real server on a loopback port and fake Odoo and the language model
with `httpx` mock transports; nothing touches the network. Load tests are marked
`benchmark` and skipped by default; run them with `pytest -m benchmark`.

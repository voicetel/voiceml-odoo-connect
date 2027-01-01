# The relay service

For the administrator deploying and operating the relay, and for the developer changing
it. Before: [Installation](installation.md). Next:
[Configuration](configuration.md#10-ai-voice-agents) or [Development](development.md).

`voiceml_relay` is the WebSocket endpoint that `<Connect><ConversationRelay>` connects
to. It is a single asyncio process built on `websockets` and `httpx`. It keeps no state
beyond the sessions it is serving: when a socket closes it delivers the transcript to
Odoo and forgets the call.

## Configuration

Everything comes from environment variables. When they are invalid, the process prints
one line naming every problem and exits with status 2.

| Variable                | Default          | Meaning                                                                                                 |
| ----------------------- | ---------------- | ------------------------------------------------------------------------------------------------------- |
| `RELAY_BIND`            | `127.0.0.1:8765` | `host:port` to listen on. An IPv6 address is written in brackets: `[::1]:8765`. The port is 1 to 65535. |
| `RELAY_ODOO_URL`        | required         | Origin of the Odoo instance: scheme and host, no path, query string or fragment. `http` or `https`.     |
| `RELAY_ODOO_DB`         | empty            | Odoo database name, sent as `X-Odoo-Database`. Needed when Odoo serves more than one database.          |
| `RELAY_ODOO_API_KEY`    | required         | [API key of the relay technical user](installation.md#mint-the-relays-api-key)                          |
| `RELAY_TRUSTED_PROXY`   | empty            | IP address of the TLS proxy whose single `X-Real-IP` header gives the client address for limits.        |
| `RELAY_MAX_SESSIONS`    | `100`            | 1 to 100,000. Counts live sessions plus verified handshakes completing the upgrade.                     |
| `RELAY_IDLE_TIMEOUT`    | `60`             | 1 to 3,600. Seconds without input before the agent ends the call.                                       |
| `RELAY_MAX_FRAME_BYTES` | `65536`          | 1,024 to 16,777,216 (16 MiB). Largest WebSocket frame accepted.                                         |
| `RELAY_TIMEOUT`         | `20`             | 1 to 300. Seconds allowed for each network phase of a request to Odoo or to the language model.         |

`RELAY_TIMEOUT` is a network timeout for each phase of a request (connecting, sending,
waiting for the next bytes), not for the whole request: a model that keeps sending is
not cut off by it. A turn is bounded separately, by 120 seconds and by what is left of
the call's maximum duration, whichever is shorter.

The messages for invalid values:

| Message                                        | Cause                                                                                                             |
| ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| RELAY_BIND must be host:port, or [ipv6]:port   | The bind address cannot be read                                                                                   |
| RELAY_BIND must name a port from 1 to 65535    | Port 0                                                                                                            |
| RELAY_ODOO_URL must be an http(s) origin       | Missing, another scheme, a host name or port that cannot be one, a user name, or a path, query string or fragment |
| RELAY_ODOO_API_KEY is required                 | Missing                                                                                                           |
| RELAY_TRUSTED_PROXY must be an IP address      | Empty is allowed; anything else must be an address                                                                |
| _NAME_ must be a number                        | A value that is not a number                                                                                      |
| _NAME_ must be between _minimum_ and _maximum_ | A number outside its range, or not finite                                                                         |

The Docker image sets `RELAY_BIND` to `0.0.0.0:8765`. Its health check asks the address
in `RELAY_BIND`, or the loopback address for `0.0.0.0` and `[::]`, so another bind needs
no change other than publishing its port. See
[Deploy the relay](installation.md#deploy-the-relay).

The language model's URL, model name and key are not configured here. Odoo sends them
for each session, from the company's settings.

## Endpoints

| Request                           | Answer                                                                               |
| --------------------------------- | ------------------------------------------------------------------------------------ |
| `GET /health`                     | `200`, body `ok`. For liveness probes.                                               |
| `GET /ws/<company_id>`            | WebSocket upgrade, after the handshake check below                                   |
| `GET /ws/<company_id>?t=<secret>` | The same, for one call: `t` is 64 lowercase hex characters; any other query is `404` |
| Any other path                    | `404`                                                                                |

The paths are fixed. A path prefix is not supported, so the relay must be served at the
root of its host: the company's Relay URL is `wss://<host>` and nothing more.

### Handshake check

Before it accepts an upgrade, the relay:

1. answers `503` if live calls plus verified upgrades have reached the session cap;
2. answers `403` at once, without asking Odoo, if `X-Twilio-Signature` is missing,
   repeated, or cannot be a signature (it must be 27 Base64 characters and a closing
   `=`), or if the `Host` header is missing or repeated;
3. admits the request to a separate verification pool. A full pool or a busy source gets
   `503`; a request over the rate limit gets `429`;
4. rebuilds the URL as `wss://<Host header><path>`;
5. calls Odoo's `voiceml_relay_verify` with the company id, that URL and the signature.
   It retries once after a transport failure other than a timeout. Both attempts share a
   deadline of at most 20 seconds and are cancelled if the connection closes;
6. answers `403` if Odoo says no, or `503` if Odoo times out or returns an error. Only a
   verified handshake can reserve a call slot, and the relay checks capacity again
   immediately before reserving it.

Odoo accepts only the URL `<company relay URL>/ws/<company id>`, optionally with
`?t=<secret>`, with a valid signature over the whole URL (both providers sign the
query). The account's API key stays in Odoo.

**One handshake, one call.** Odoo gives every agent call a random secret of its own
(`voiceml.call.relay_binding`) and puts it in the call's relay URL. Inbound calls get it
when Odoo answers the call; outbound calls get it before the call is placed. The relay
passes the secret back in the context of `voiceml_relay_start`, and Odoo refuses to
start a session whose secret is not the call's ("This relay session is not for this
call."). A signature captured from one call's handshake thus opens no other call. A call
logged before the upgrade to 20.0.2.73.0 has no secret and starts without one; the
migration records that moment, and any later call without a secret is refused. The
secret travels in the URL's query: keep query strings out of the proxy's access log.

The relay makes four to 32 verifications at the same time, twice `RELAY_MAX_SESSIONS`
within those bounds. One source gets at most half of them, so that calls a provider's
node starts together are served and the other half stays free for other sources. Each
source can start eight per second with a burst of 12. The process-wide limit is 40 per
second with a burst of 64. Established calls do not use these allowances. During
overload, some new attempts can be refused even if they are signed; retry with backoff.
The relay does not accept a handshake if Odoo cannot validate it.

### Edge limits for WebSocket upgrades

Apply rate limits to `/ws/` at the TLS proxy as well as in the relay: per-client and
per-host `limit_req` limits answering `429` (`limit_req_status 429`), a `limit_conn`
limit, health checks (`location = /health`) outside the handshake limits, and `404` for
every other path. The one complete nginx configuration for this, with the WebSocket
upgrade headers, `Host` preservation and timeouts, is in
[TLS and the reverse proxy](installation.md#tls-and-the-reverse-proxy). Adjust the
limits for the deployment's expected call rate and the provider's use of shared
addresses.

Keep the plain relay listener on loopback or on a private network reached only by the
TLS proxy. Set `RELAY_TRUSTED_PROXY` to the proxy's transport address (for example
`127.0.0.1`) and have the proxy send one `X-Real-IP: $remote_addr` header for `/ws/`
requests. Only a single valid address in `X-Real-IP`, received from that configured
transport peer, is used for per-source limits; missing, repeated, malformed or untrusted
headers fall back to the transport peer. `X-Forwarded-For` is never used. When nginx is
behind a load balancer, configure its real-IP module with only that load balancer's
addresses before using per-source limits. Untrusted forwarded headers must not determine
the source address.

## Session lifecycle

```mermaid
stateDiagram-v2
    [*] --> WaitingForSetup: socket accepted
    WaitingForSetup --> Live: setup with a known Call SID
    WaitingForSetup --> [*]: no setup within the idle timeout, or Odoo refuses the call
    Live --> Live: prompt, dtmf, interrupt
    Live --> Ending: tool ends or transfers, a limit, a model error, an internal fault
    Live --> Finishing: socket closed
    Ending --> Finishing: farewell and end sent
    Finishing --> [*]: summary if the caller spoke, then voiceml_relay_finish
```

### One logical session, one socket at a time

The relay gives every WebSocket an id of its own, 32 hexadecimal characters, and sends
it with each request it makes to Odoo for that socket: in the request's `context`, under
`voiceml_relay_session`. The provider's `sessionId` is separate and stable across a
reconnect; it travels under `voiceml_relay_provider_session`. Odoo gives the call to the
current socket:

- while a socket holds a call, `voiceml_relay_start` is refused for any other socket,
  except a reconnect with the same provider `sessionId`. The relay then closes that
  socket with code 1000 without a word, and offers its checkpoint and result to Odoo;
  Odoo stores only the lease holder's result;
- `voiceml_relay_tool` runs only for the current socket;
- `voiceml_relay_finish` is stored once, from the current socket, and ends its hold. A
  delivery that is repeated, late, or from a superseded socket changes nothing.

A socket holds its call until it finishes, and no longer than the agent's maximum call
duration plus three minutes: by then a session has reached its limit and had the 15 and
60 seconds of [Finishing](#finishing). The hold needs no renewal, because a session
cannot outlive it. After a relay that was killed, a call cannot be started again until
that time is up.

With `applicationReconnect="true"`, a provider reconnect sends the same `sessionId`,
`connectionType="reconnect"`, and `reconnectAttempt`. Odoo hands the lease to the new
socket immediately, even if the old socket is still summarizing its result. The old
socket can no longer run tools or deliver a result over the new one. The relay restores
the prior history, transcript, turn count and deadline from its in-process session or
the checkpoint in Odoo, then processes the provider's replayed events in order. A
reconnect therefore continues the same conversation rather than starting a new one. The
relay matches a reconnect to the earlier socket by company, Call SID and provider
`sessionId` together, so a session id never carries one call's conversation to another
call. A turn cut while a tool call was out is restored with that call answered as
`{"error": "interrupted; it may have run"}`: the model can carry on, and knows the tool
may already have run in Odoo.

Reconnect start answers can arrive out of order. A lower `reconnectAttempt` whose answer
arrives after a higher one is closed with code 1000 and does not replace the higher
attempt in the relay's registry. Every socket still offers its checkpoint and result to
Odoo, and Odoo's lease check decides which one may store them.

A reconnect whose checkpoint is missing or rejected restores only the transcript and
summary. Its history starts empty, its turn count restarts at 0, and its deadline
restarts at a full maximum call duration.

Together with the Call SID, the provider `sessionId` moves a held call to a new socket
and returns its checkpoint. Treat it as a secret: Odoo and the relay never log it, and
Odoo shows it to system administrators only.

A different logical session can start after the previous one finishes `disconnected`
while the call itself is still in progress. Its transcript and summary are added after
what the first session delivered, and its outcome replaces `disconnected`. For a
reconnect of the same provider session, the cumulative result replaces the earlier
disconnected checkpoint instead, so it is not duplicated.

Odoo runs the relay's requests for one call one after the other: each waits for the one
before it and reads the call again. The recording reservation is made under that lock,
but the provider's start-recording request runs after commit, so a slow provider cannot
delay the call's webhooks. A failed request clears the reservation for a later retry;
successful starts still ask for only one recording.

The socket and provider ids travel in the context so that the relay and the connector
can be upgraded in either order; see [Upgrading](upgrading.md).

### Messages from the provider

| Type        | Fields used                                                  | Handling                                                                                                                                            |
| ----------- | ------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `setup`     | `callSid`, `sessionId`, `connectionType`, `reconnectAttempt` | Calls `voiceml_relay_start`. A malformed, unknown or already held Call SID closes the socket. A reconnect must carry the same provider `sessionId`. |
| `prompt`    | `voicePrompt`, `last`                                        | With `last: true`, a caller turn. Interim transcripts are ignored.                                                                                  |
| `dtmf`      | `digit`                                                      | A caller turn reading "(caller pressed N)"                                                                                                          |
| `interrupt` | `utteranceUntilInterrupt`                                    | Handled at once, not queued; see [Interruptions](#interruptions)                                                                                    |
| `info`      | `name`, `description`                                        | Logged, but never the description itself: only the name, an error code found in the description, and its length                                     |
| `error`     | `description`                                                | Logged as a warning, in the same reduced form                                                                                                       |
| other       |                                                              | Ignored                                                                                                                                             |

A frame that is not a JSON object with a string `type` counts as malformed. Ten
malformed frames in a row end the session with the outcome `error`. A frame larger than
`RELAY_MAX_FRAME_BYTES` closes the connection, with the same outcome.

`setup`, final `prompt` and `dtmf` messages wait in a queue for their turn. The queue
holds 64 of them; a message that arrives while it is full is dropped and logged as
`event_dropped`.

### Messages to the provider

| Type         | When                                                                                                                  |
| ------------ | --------------------------------------------------------------------------------------------------------------------- |
| `text`       | Each piece of the model's reply, with `last: false`; the final piece carries `last: true`                             |
| `sendDigits` | The `press_keys` tool, when the profile allows it                                                                     |
| `language`   | The `switch_language` tool, when the profile allows it; sets both `ttsLanguage` and `transcriptionLanguage`           |
| `end`        | The session is over. `handoffData` is a JSON string: `{"action": "hangup"}` or `{"action": "transfer", "user_id": N}` |

The relay does not say goodbye itself. After `end`, Odoo's `<Connect>` action answers
with the goodbye, so it is spoken once and in full. Only after a failure does the relay
first send "I am sorry, something went wrong. Please call again later." That happens
when:

- the language model request fails, or its stream carries an error event;
- the model's reply is empty: no words and no tool calls;
- the model's reply after the last tool round has tool calls but no words;
- a turn takes longer than 120 seconds;
- the session hits an internal fault (logged as `session_failed`).

In each case the outcome is `error`.

### A caller turn

1. Check the turn and duration limits; past either, end the session.
2. Append the caller's text to the history and the transcript.
3. Stream `/chat/completions` with the enabled tools.
4. Forward text as it arrives. One piece is held back so the last one can be marked
   `last: true`.
5. If the reply contains tool calls, validate each against its schema, call
   `voiceml_relay_tool`, append the result, and go back to step 3. At most four tool
   calls of one reply are run; if there were more, the model is told how many were not
   run.
6. After three tool rounds, the next request still lists the tools but sets
   `tool_choice` to `"none"`, so the model answers in words.
7. Trim the history to the last 24 messages, cutting at a caller turn.

Turns are handled one at a time. Input that arrives during a turn waits for it. A turn
may take 120 seconds at most, or what is left of the call's maximum duration if that is
less.

When Odoo refuses a tool with a client error (HTTP 4xx), the first 200 characters of its
message are given to the model with the error, so the agent can tell the caller why.
Other failures give the model "the tool could not be run" only.

### Interruptions

An `interrupt` message says how much of the agent's speech the caller heard.

- **The model's words for a reply have begun to arrive.** The interrupt is for that
  reply, and the relay cancels it. If some of it was sent, the relay closes the open
  message and keeps what the caller heard in the history and the transcript; when the
  provider reports an empty utterance, the text that was already sent is kept. If only
  the first piece has arrived, it is still held back (see
  [A caller turn](#a-caller-turn), step 4): nothing of the reply is sent or kept, and
  the reply before it is left as it is.
- **The model has not said a word of the reply yet**, or **the reply was already
  complete.** Nothing is cancelled. If the reported utterance is shorter than the last
  complete reply, that reply is shortened to it in the history, and the transcript gets
  the line "(caller interrupted after: …)".

### Finishing

When a session that was set up ends, for any reason, the relay:

1. asks the model for a summary of at most two sentences (one non-streaming request, 120
   tokens). A failure gives an empty summary. The request is skipped, and the summary is
   empty, when the caller never took a turn.
2. when the socket dropped (outcome `disconnected`), checkpoints the history,
   transcript, summary, turn count and deadline through `voiceml_relay_state`, so a
   later socket or relay process can restore them. This is best-effort and bounded; it
   does not prevent the result delivery. A call that ended needs no checkpoint, and Odoo
   clears the one it has when the call reaches its final status. Odoo refuses a
   checkpoint nested more than 32 levels deep or longer than 500,000 characters.
3. calls `voiceml_relay_finish` with the transcript (the last 200,000 characters), the
   summary and the outcome. This call is made up to four times, waiting 0.5, 1 and 2
   seconds between attempts, on transport errors, timeouts included, and on HTTP 408,
   429 and 5xx.
4. logs `finish_failed` at error level if Odoo still refuses. The transcript is then
   lost. A socket superseded by a reconnect still offers its result; Odoo stores only
   the lease holder's result.

A session that was never set up sends Odoo nothing when no setup arrived, the Call SID
was malformed, or `voiceml_relay_start` was refused. If the start request timed out or
was cancelled after being sent, or its answer was lost on the way, the relay makes a
best-effort `voiceml_relay_finish` with an empty transcript and `disconnected` (`error`
when the provider sent no `sessionId`), releasing a lease Odoo may have accepted. An
abandoned reconnect is delivered as a new result delivery, so it preserves the prior
checkpoint instead of replacing it with an empty one.

When the socket closes before the session has ended in a way of its own (a tool that
ends or transfers, a limit, a failure), the way it closed decides the outcome:

| How the socket closed                                                                                          | Outcome        |
| -------------------------------------------------------------------------------------------------------------- | -------------- |
| The provider closed it with code 1000, as both providers do after a hangup                                     | `completed`    |
| The provider closed it with another code, such as 1001, or it was lost with no close frame                     | `disconnected` |
| The relay closed it because it is stopping, or the provider stopped answering pings                            | `disconnected` |
| The relay closed it over what the provider sent: a frame over the size limit, or ten malformed frames in a row | `error`        |

`disconnected` says that the relay lost the socket, not that the call ended. With
`applicationReconnect="true"`, the provider can reconnect the same logical session and
restore its state; without it, a later session can still be started while the call is in
progress. To a connector from before this outcome existed, which does not confirm the
session's id at the start, the relay reports `error` instead.

These are wall-clock limits independent of `RELAY_TIMEOUT`: the summary has 15 seconds,
transcript delivery has a separate 60 seconds including retries and their delays, and
closing the model client has 5 seconds. If the summary runs out of time, the relay still
attempts to send the transcript with an empty summary. The initial `voiceml_relay_start`
request has a separate 20-second limit and is cancelled if the caller disconnects.

## The language model

Any endpoint that implements OpenAI's chat completions API works.

- Streaming requests send `model`, `messages`, `stream: true` and, when the agent has
  tools, `tools` in function-calling form. The request after the last tool round adds
  `tool_choice: "none"`.
- The response must be server-sent events. `data: [DONE]` ends the stream; a stream that
  simply ends is accepted too. An event with an `error` member fails the turn.
- Text deltas and tool-call deltas are both supported; tool-call arguments may arrive in
  pieces.
- The summary request sends `max_tokens`.

Model responses are bounded while they are read, before they are put together: one SSE
event may hold at most 256 lines and 65,536 raw bytes (including line breaks), reply
text at most 32,768 characters and 65,536 UTF-8 bytes, and a reply at most 16 tool
calls, 512 bytes of tool name, 256 bytes of tool call id, 16,384 UTF-8 bytes of
arguments per call and 65,536 UTF-8 bytes of arguments across calls. Past any of these
limits the turn fails as a model error and the call ends with the apology. The summary
response is read up to 262,144 bytes; a larger or unreadable one gives an empty summary.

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

Session events carry `call_sid` and `company_id`; the setup refusals and start losses
before a session is accepted carry `requested_call_sid` instead. Prompts, transcripts
and keys are never logged. The description of a provider `info` or `error` message is
not logged either, because it may quote the call: the log line has `name`, `code` and
`length` only.

| Event                 | Level   | Meaning                                                                                                                    |
| --------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------- |
| `listening`           | info    | The server started; carries `bind` and `max_sessions`                                                                      |
| `session_started`     | info    | Setup accepted; lists the tool names                                                                                       |
| `session_reconnected` | info    | A reconnect restored the conversation; carries `attempt` and `restored`                                                    |
| `session_finished`    | info    | Outcome and number of turns                                                                                                |
| `setup_refused`       | warning | The setup message had an invalid session identity; carries `requested_call_sid`                                            |
| `start_lost`          | warning | A sent start request's answer was lost; carries `requested_call_sid`                                                       |
| `state_save_failed`   | warning | A checkpoint could not be saved; carries the Odoo `status`, or `reason: deadline`                                          |
| `info`                | info    | An `info` message from the provider: `name`, `code`, `length`                                                              |
| `handshake_refused`   | warning | Odoo did not confirm a handshake's signature                                                                               |
| `handshake_throttled` | warning | Verification saturation or rate limiting; aggregates refused requests at most once every 30 seconds                        |
| `start_refused`       | warning | Odoo refused `voiceml_relay_start`; carries the HTTP `status`                                                              |
| `tool_refused`        | warning | Odoo refused a tool call; carries `tool` and `status`                                                                      |
| `odoo_retry`          | warning | A retry of `voiceml_relay_finish`; carries `status` and `attempt`                                                          |
| `socket_closed`       | warning | The socket closed otherwise than by the provider's code 1000; carries the `code` received, or `null`                       |
| `malformed_frames`    | warning | Ten malformed frames in a row                                                                                              |
| `event_dropped`       | warning | A caller event arrived while 64 were already waiting                                                                       |
| `error`               | warning | An `error` message from the provider: `name`, `code`, `length`                                                             |
| `verify_unavailable`  | error   | Odoo could not be reached, or answered with an error, during a handshake; carries `status` (0 when no answer was received) |
| `model_error`         | error   | The language model request failed, the reply was unusable, or a turn took too long; carries `error`                        |
| `session_failed`      | error   | An internal fault ended the session; carries the error's type                                                              |
| `start_timeout`       | warning | The Odoo setup request reached its wall-clock limit                                                                        |
| `summary_timeout`     | warning | Summary deadline expired; transcript delivery will continue without a summary                                              |
| `finish_failed`       | error   | The transcript could not be delivered; `reason: deadline` means the total delivery budget expired                          |
| `shutdown_timeout`    | error   | The relay ran out of time to drain outstanding connections and sessions                                                    |
| `odoo_close_timeout`  | warning | The shared Odoo client did not close within 5 seconds at shutdown                                                          |
| `model_close_timeout` | warning | A session's language model client did not close within 5 seconds                                                           |

A handshake refused by the relay itself for a missing or repeated header, malformed
signature, wrong path or full call capacity is not logged. Monitor HTTP `429` and `503`
at the edge along with `handshake_throttled` and `verify_unavailable` in the relay logs.

## Operating it

- **TLS.** The relay serves plain WebSocket; terminate TLS in front of it, at the root
  of a host name. See
  [TLS and the reverse proxy](installation.md#tls-and-the-reverse-proxy).
- **Scaling.** Sessions are independent and hold no shared state, so several relay
  processes can sit behind one load balancer. A WebSocket stays on the process that
  accepted it.
- **Capacity.** One process handles `RELAY_MAX_SESSIONS` live calls and verified
  upgrades. Signature verification uses a separate pool. A finished call frees its live
  slot before transcript delivery. The combined number of verified upgrades, live calls
  and sessions still finalizing is capped at twice `RELAY_MAX_SESSIONS`. The measured
  time from a caller's final prompt to the first token sent, excluding the model's own
  latency, is a few tens of milliseconds at 100 concurrent sessions.
- **Restarts.** On `SIGTERM` or `SIGINT` the relay closes every socket with code 1001
  and waits for sessions to deliver their transcripts, with the outcome `disconnected`
  for a call that was still going on. The drain has a 100-second limit, followed by up
  to 5 seconds to close the shared Odoo client. Both limits apply even with
  `RELAY_TIMEOUT=300`. Give the process a stop timeout of 120 seconds: `compose.yaml`
  sets `stop_grace_period: 120s`, and with `docker run` use `--stop-timeout 120`. A
  process that is killed outright loses the transcripts of the calls it was serving.
- **Upgrades.** The relay and the connector can be upgraded in either order, and relays
  of both kinds can run side by side meanwhile; what each combination does is in
  [Upgrading](upgrading.md).
- **Odoo outages.** New handshakes are refused with `503` while Odoo is down. Live calls
  continue to talk; tools fail and the model is told so.
- **Key rotation.** Mint a new key, put it in the relay's environment or env file and
  restart the relay so it loads the new environment; verify the relay runs on the new
  key, then delete the old key last. The numbered steps and the recreate/restart
  commands per deployment method are in
  [Mint the relay's API key](installation.md#mint-the-relays-api-key).

## Running the tests

```bash
cd voiceml_relay
pip install -e '.[test]'
pytest --cov --cov-fail-under=95
mypy
```

The tests start a real server on a loopback port and fake Odoo and the language model
with `httpx` mock transports; nothing touches the network. Continuous integration runs
the same two commands on Python 3.10 and 3.12 and fails below 95% coverage. Load tests
are marked `benchmark` and skipped by default; run them with `pytest -m benchmark`.

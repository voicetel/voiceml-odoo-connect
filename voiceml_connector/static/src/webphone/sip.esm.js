/** @odoo-module **/
// Thin wrapper over the vendored sip.js UMD (static/lib/sip.js/sip.min.js),
// which assigns to `globalThis.SIP`. Kept separate so the component can be
// tested without a real SIP stack.

export function getSIP() {
    return globalThis.SIP;
}

export function makeUserAgent(config) {
    const {UserAgent, WebSocketInterface} = getSIP();
    return new UserAgent({
        uri: UserAgent.makeURI(`sip:${config.username}@${config.domain}`),
        transportConstructor: WebSocketInterface,
        transportOptions: {server: `wss://${config.domain}`},
        authorizationUsername: config.username,
        authorizationPassword: config.password,
        userAgentString: "voiceml-odoo",
        logLevel: "error",
        sessionDescriptionHandlerFactoryOptions: {
            constraints: {audio: true, video: false},
        },
    });
}

export function makeTarget(number, domain) {
    const {UserAgent} = getSIP();
    return UserAgent.makeURI(`sip:${number}@${domain}`);
}

export function sendDtmf(session, digits) {
    // Sip.js 0.21 sends DTMF with an INFO request carrying RFC 4733.
    session.info({
        contentDisposition: "render",
        contentType: "application/dtmf-relay",
        content: `Signal=${digits}\r\nDuration=100`,
    });
}

// Preferred audio codec order: Opus, PCMU (μ-law), PCMA (A-law), CN, DTMF.
const CODECS = ["opus", "PCMU", "PCMA", "CN", "telephone-event"];

export function codecModifier(description) {
    const sdp = description.sdp || "";
    const lines = sdp.split("\r\n");
    const audio = lines.findIndex((line) => line.startsWith("m=audio"));
    if (audio === -1) {
        return Promise.resolve(description);
    }
    const codec = {};
    for (const line of lines) {
        const map = /^a=rtpmap:(\d+)\s+([^/\s]+)/.exec(line);
        if (map) {
            codec[map[1]] = map[2];
        }
    }
    const parts = lines[audio].split(" ");
    const payloads = parts.slice(3);
    const kept = payloads
        .map((payload) => ({
            payload,
            name: codec[payload],
            rank: CODECS.indexOf(codec[payload] || ""),
        }))
        .filter((entry) => entry.rank >= 0)
        .sort((a, b) => a.rank - b.rank)
        .map((entry) => entry.payload);
    parts.splice(3, parts.length - 3, ...kept);
    lines[audio] = parts.join(" ");
    const keep = new Set(kept);
    const filtered = lines.filter((line) => {
        const known = /^a=(rtpmap|fmtp):(\d+)/.exec(line);
        return !known || keep.has(known[2]);
    });
    // Opus with forward error correction.
    const opus = payloads.find((payload) => codec[payload] === "opus");
    for (let i = 0; i < filtered.length; i++) {
        if (
            opus &&
            filtered[i].startsWith(`a=fmtp:${opus}`) &&
            !filtered[i].includes("useinbandfec=1")
        ) {
            filtered[i] = `${filtered[i]};useinbandfec=1`;
        }
    }
    description.sdp = filtered.join("\r\n");
    return Promise.resolve(description);
}

/** @odoo-module **/
// Thin wrapper over the vendored sip.js UMD (static/lib/sip.js/sip.min.js),
// which assigns to `globalThis.SIP`. Kept separate so the component can be
// tested without a real SIP stack.

export function getSIP() {
    return globalThis.SIP;
}

export function makeUserAgent(config) {
    const { UserAgent, WebSocketInterface } = getSIP();
    return new UserAgent({
        uri: UserAgent.makeURI(`sip:${config.username}@${config.domain}`),
        transportConstructor: WebSocketInterface,
        transportOptions: { server: `wss://${config.domain}` },
        authorizationUsername: config.username,
        authorizationPassword: config.password,
        userAgentString: "voiceml-odoo",
        logLevel: "error",
        sessionDescriptionHandlerFactoryOptions: {
            constraints: { audio: true, video: false },
        },
    });
}

export function makeTarget(number, domain) {
    const { UserAgent } = getSIP();
    return UserAgent.makeURI(`sip:${number}@${domain}`);
}

export function sendDtmf(session, digits) {
    // sip.js 0.21 sends DTMF with an INFO request carrying RFC 4733.
    session.info({
        contentDisposition: "render",
        contentType: "application/dtmf-relay",
        content: `Signal=${digits}\r\nDuration=100`,
    });
}

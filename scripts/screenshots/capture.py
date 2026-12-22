"""Take the documentation's screenshots of a database filled by ``seed.py``.

Run by ``run.sh`` inside the Odoo container. It drives headless Chrome over the
developer-tools socket. The pages, the panel and the server are the real ones; only
the provider's SDK in the page is replaced, by the module's own simulated phone, so
that calls ring and connect without a provider.
"""

import base64
import io
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websocket
from PIL import Image

BASE = "http://127.0.0.1:8069"
OUT = Path(sys.argv[1])
ONLY = set(sys.argv[2:])
PORT = 9446
MENU = ".o_voiceml_webphone_menu"

# The phone uses globalThis.VoiceML when it is there, instead of the bundled SDK
FAKE_SDK = """
globalThis.VoiceML = {
    get Device() {
        const {PracticeDevice} = odoo.loader.modules.get(
            "@voiceml_connector/webphone/practice.esm"
        );
        return class extends PracticeDevice {
            static practice = false;
            constructor(...args) {
                super(...args);
                globalThis.shotDevice = this;
            }
        };
    },
};
"""


def say(*parts):
    sys.stdout.write(" ".join(map(str, parts)) + "\n")


def login(user):
    body = {
        "jsonrpc": "2.0",
        "params": {"db": "shots", "login": user, "password": user},
    }
    request = urllib.request.Request(
        f"{BASE}/web/session/authenticate",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request) as answer:
        cookies = answer.headers.get_all("Set-Cookie")
    return next(
        c.split(";")[0].split("=", 1)[1]
        for c in reversed(cookies)
        if c.startswith("session_id=")
    )


class Browser:
    def __init__(self, session):
        self.count = 0
        self.process = subprocess.Popen(
            [
                "google-chrome",
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--hide-scrollbars",
                f"--remote-debugging-port={PORT}",
                "--remote-allow-origins=*",
                f"--user-data-dir={tempfile.mkdtemp()}",
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _attempt in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json") as tabs:
                    page = next(t for t in json.load(tabs) if t["type"] == "page")
                break
            except (OSError, StopIteration):
                time.sleep(0.3)
        self.socket = websocket.create_connection(
            page["webSocketDebuggerUrl"], timeout=60
        )
        for domain in ("Network", "Runtime", "Page"):
            self.send(f"{domain}.enable")
        self.send("Network.setCookie", name="session_id", value=session, url=BASE)
        self.send("Emulation.setTimezoneOverride", timezoneId="America/New_York")
        self.send("Page.addScriptToEvaluateOnNewDocument", source=FAKE_SDK)

    def send(self, method, **params):
        self.count += 1
        self.socket.send(
            json.dumps({"id": self.count, "method": method, "params": params})
        )
        while True:
            message = json.loads(self.socket.recv())
            if message.get("method") == "Runtime.exceptionThrown":
                details = message["params"]["exceptionDetails"]
                say("page error:", json.dumps(details)[:400])
            if message.get("id") == self.count:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message["result"]

    def js(self, expression):
        result = self.send(
            "Runtime.evaluate",
            expression=expression,
            awaitPromise=True,
            returnByValue=True,
        )
        if "exceptionDetails" in result:
            raise RuntimeError(f"{expression}: {result['exceptionDetails']}")
        return result["result"].get("value")

    def wait(self, selector, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            if self.js(f"!!document.querySelector({json.dumps(selector)})"):
                time.sleep(0.6)  # the rest of the same render
                return
            time.sleep(0.2)
        raise RuntimeError(f"not on the page: {selector}")

    def click(self, selector):
        self.wait(selector)
        self.js(f"document.querySelector({json.dumps(selector)}).click()")
        time.sleep(0.8)

    def type(self, selector, text):
        self.wait(selector)
        self.js(f"document.querySelector({json.dumps(selector)}).focus()")
        self.send("Input.insertText", text=text)
        time.sleep(1.2)

    def size(self, width, height):
        self.send(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=2,
            mobile=False,
        )

    def open(self, path, selector, width=1280, height=800):
        self.size(width, height)
        self.send("Page.navigate", url=f"{BASE}/odoo/{path}")
        time.sleep(1)
        self.wait(selector)
        self.js("document.fonts.ready.then(() => true)")
        time.sleep(1.2)

    def shot(self, name, selector=None):
        """The window, or one element of it, as a small PNG."""
        params = {}
        if selector:
            box = self.js(
                "(() => {const r = document.querySelector("
                f"{json.dumps(selector)}).getBoundingClientRect();"
                "return [r.x, r.y, r.width, r.height]})()"
            )
            x, y, width, height = box
            params["clip"] = {
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "scale": 1,
            }
        data = base64.b64decode(self.send("Page.captureScreenshot", **params)["data"])
        image = Image.open(io.BytesIO(data)).convert("RGB")
        image = image.quantize(256, dither=Image.Dither.NONE)
        image.save(OUT / f"{name}.png", optimize=True)
        say(
            f"{name}.png",
            image.size,
            (OUT / f"{name}.png").stat().st_size // 1024,
            "KB",
        )

    def record(self, model, domain):
        """The id of the one record the domain finds."""
        payload = json.dumps(
            {
                "jsonrpc": "2.0",
                "params": {
                    "model": model,
                    "method": "search",
                    "args": [domain],
                    "kwargs": {"limit": 1},
                },
            }
        )
        found = self.js(
            "fetch('/web/dataset/call_kw', {method: 'POST', headers: "
            "{'Content-Type': 'application/json'}, body: "
            f"{json.dumps(payload)}}}).then((r) => r.json()).then((r) => r.result)"
        )
        if not found:
            raise RuntimeError(f"no {model} for {domain}")
        return found[0]

    # The phone

    def phone(self, tab=None):
        """Open the panel, on one of its tabs."""
        self.wait(".o_voiceml_webphone > button")
        if not self.js(f"!!document.querySelector('{MENU}')"):
            self.click(".o_voiceml_webphone > button")
        self.wait(f"{MENU} .o_voiceml_status_dot.registered")
        if tab:
            self.click(f"{MENU} [data-tab={tab}]")
            time.sleep(1)

    def ring(self, number):
        self.wait(".o_voiceml_webphone > button")
        end = time.time() + 20
        while not self.js("!!globalThis.shotDevice?.listeners.incoming"):
            if time.time() > end:
                raise RuntimeError("the phone did not register")
            time.sleep(0.2)
        time.sleep(1)
        self.js(f"void shotDevice.simulateIncoming({json.dumps(number)})")
        self.wait(f"{MENU} .o_voiceml_caller")
        time.sleep(1.5)


ACTION = "action-voiceml_connector.action_voiceml_"


def wanted(*names):
    return not ONLY or bool(ONLY & set(names))


def take_phone(b):
    """The panel's tabs. The waiting callers come first: they time out."""
    b.open(f"{ACTION}call", ".o_data_row")

    if wanted("phone-queues"):
        b.phone("queues")
        b.wait(".o_voiceml_queue_entry")
        b.shot("phone-queues", MENU)
    for tab, ready in (
        ("recent", None),
        ("messages", ".o_voiceml_thread_line"),
        ("activities", None),
    ):
        if wanted(f"phone-{tab}"):
            b.phone(tab)
            if ready:
                b.wait(ready)
            b.shot(f"phone-{tab}", MENU)
    if wanted("phone-conversation"):
        b.phone("messages")
        b.click(".o_voiceml_thread_line[data-number='+12125550111']")
        b.wait(".o_voiceml_text")
        b.shot("phone-conversation", MENU)
        b.open(f"{ACTION}call", ".o_data_row")
    if wanted("phone-keypad"):
        b.phone("keypad")
        b.type(f"{MENU} input[placeholder='Name or number']", "ma")
        b.shot("phone-keypad", MENU)


def take_pages(b):
    def form(model, domain, action):
        return f"{action}/{b.record(model, domain)}"

    b.open(f"{ACTION}call", ".o_data_row")
    sofia = b.record("res.partner", [["name", "=", "Sofia Lindqvist"]])
    if wanted("call-log"):
        b.open(f"{ACTION}call", ".o_data_row")
        b.shot("call-log")
    if wanted("ai-agent-call"):
        path = form("voiceml.call", [["agent_id", "!=", False]], f"{ACTION}call")
        b.open(path, ".o_form_sheet", height=1000)
        b.shot("ai-agent-call")
    if wanted("incoming-call", "phone-active-call"):
        b.open(f"action-base.action_partner_form/{sofia}", ".o-mail-Message")
        b.ring("+12125550111")
        b.shot("incoming-call")
        b.click(f"{MENU} .btn-success")
        time.sleep(7)
        b.shot("phone-active-call", MENU)
    if wanted("contact"):
        b.open(
            f"action-base.action_partner_form/{sofia}", ".o-mail-Message", height=1240
        )
        b.shot("contact")
    if wanted("crm-lead"):
        path = form(
            "crm.lead",
            [["partner_id", "=", sofia]],
            "action-crm.crm_lead_action_pipeline",
        )
        b.open(path, ".nav-link[name=voiceml_recorded_calls]", height=900)
        b.click(".nav-link[name=voiceml_recorded_calls]")
        b.shot("crm-lead")

    for name, model, domain, action, height in (
        (
            "number-routing",
            "voiceml.number",
            [["friendly_name", "=", "Main Line"]],
            "number",
            660,
        ),
        ("ai-agent", "voiceml.agent", [], "agent", 860),
        ("menu", "voiceml.menu", [["name", "=", "Main Menu"]], "menu", 780),
    ):
        if wanted(name):
            b.open(
                form(model, domain, f"{ACTION}{action}"), ".o_form_sheet", height=height
            )
            b.shot(name)
    if wanted("sip-extensions"):
        b.open(f"{ACTION}sip_extension", ".o_data_row", height=420)
        b.shot("sip-extensions")
    if wanted("sip-domain"):
        path = form(
            "voiceml.sip.domain",
            [["domain_name", "=", "harborline.sip.example.com"]],
            f"{ACTION}sip_domain",
        )
        b.open(path, ".o_form_sheet", height=1040)
        b.shot("sip-domain")
    if wanted("numbers-list"):
        b.open(f"{ACTION}number", ".o_data_row", height=400)
        b.shot("numbers-list")
    if wanted("number-hours"):
        path = form(
            "voiceml.number",
            [["friendly_name", "=", "Main Line"]],
            f"{ACTION}number",
        )
        b.open(path, ".o_form_sheet", height=1600)
        b.shot("number-hours")
    if wanted("settings"):
        b.open(
            "settings", ".settings_tab .tab[data-key=voiceml_connector]", height=1000
        )
        b.click(".settings_tab .tab[data-key=voiceml_connector]")
        b.shot("settings")


chrome = Browser(login("dana"))
try:
    take_phone(chrome)
    take_pages(chrome)
finally:
    chrome.process.kill()

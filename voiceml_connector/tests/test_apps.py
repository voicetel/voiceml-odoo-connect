from unittest.mock import patch
from xml.etree import ElementTree as ET

import httpx
from psycopg2.errors import SerializationFailure

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged

from ..controllers.main import VoiceMLWebhooks
from .common import VoiceMLHttpCase, json_response, sid


@tagged("post_install", "-at_install")
class TestApps(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app = cls.env["voiceml.app"].create({"name": "Menu", "app_type": "markup"})
        cls.number = cls.env["voiceml.number"].create(
            {"phone": "+15005550006", "sid": sid("PN", 1), "app_id": cls.app.id}
        )

    def render(self, path=None, **params):
        response = self.post(
            path or f"/voiceml/webhook/app/{self.app.id}",
            {"From": "+15005550100", **params},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return ET.fromstring(response.content)

    def test_markup(self):
        self.app.markup = "<Response><Say>Hello {{ params.From }}</Say></Response>"
        self.assertEqual(self.render()[0].text, "Hello +15005550100")
        root = self.render(
            "/voiceml/webhook/number", To="+15005550006", CallSid=sid("CA", 1)
        )
        self.assertEqual(root[0].tag, "Say", "the number route renders its app")
        # request values are escaped, so they cannot inject verbs
        root = self.render(From="</Say><Hangup/><Say>")
        self.assertEqual([e.tag for e in root], ["Say"])

    def test_markup_escapes_xml_text_and_attributes(self):
        self.app.markup = (
            "<Response><Say>{{ params.Text }}</Say>"
            '<Dial callerId="{{ params.From }}"><Number>1</Number></Dial></Response>'
        )
        text = "a < b & c > d \"quoted\" 'single'"
        caller_id = "x\" y=1; <Hangup/> & '"
        response = self.post(
            f"/voiceml/webhook/app/{self.app.id}",
            {"From": caller_id, "Text": text},
        )
        self.assertEqual(response.status_code, 200, response.text)
        root = ET.fromstring(response.content)
        self.assertEqual([e.tag for e in root], ["Say", "Dial"])
        self.assertEqual(root[0].text, text)
        self.assertEqual(root[1].get("callerId"), caller_id)
        self.assertNotIn(b"<Hangup/>", response.content)

    def test_markup_sandbox(self):
        for template in (
            "{{ params.__class__.__mro__ }}",
            "{{ ''.__class__.__mro__[1].__subclasses__() }}",
            "{{ cycler.__init__.__globals__.os }}",
        ):
            self.app.markup = f"<Response><Say>{template}</Say></Response>"
            # the escape is refused, and the caller gets a hang-up, not an error
            with self.subTest(template=template), self.assertLogs(level="ERROR"):
                self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_invalid_markup_hangs_up(self):
        for markup in ("<Say>no root</Say>", "<Response>", "plain"):
            self.app.markup = markup
            with self.assertLogs(
                "odoo.addons.voiceml_connector.controllers.main", "WARNING"
            ):
                self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_python(self):
        self.app.write(
            {
                "app_type": "python",
                "code": "response = [E('Say', 'Hi ' + params['From']), E('Hangup')]",
            }
        )
        self.assertEqual([e.tag for e in self.render()], ["Say", "Hangup"])
        self.app.code = "response = 'not an element'"
        with self.assertLogs(
            "odoo.addons.voiceml_connector.controllers.main", "WARNING"
        ):
            self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_python_escapes(self):
        for code in (
            "import os",
            "response = E.__globals__",
            "response = ().__class__.__bases__[0].__subclasses__()",
            "response = open('/etc/passwd').read()",
        ):
            with self.subTest(code=code):
                try:
                    with self.env.cr.savepoint():
                        self.app.write({"code": code, "app_type": "python"})
                except ValidationError:
                    continue  # refused when saved
                with self.assertLogs(level="ERROR"):
                    self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_source_is_checked_when_saved(self):
        with self.assertRaisesRegex(ValidationError, "cannot run"):
            self.app.markup = "<Response>{% if %}</Response>"
        with self.assertRaisesRegex(ValidationError, "cannot run"):
            self.app.write({"app_type": "python", "code": "import os"})
        with self.assertRaisesRegex(ValidationError, "cannot run"):
            self.app.write({"app_type": "python", "code": "response = ("})
        self.app.write({"app_type": "python", "code": "response = E('Hangup')"})

    def test_failing_method_hangs_up(self):
        def voiceml_route_boom(self, params):
            raise ZeroDivisionError

        with patch.object(
            type(self.env["res.partner"]),
            "voiceml_route_boom",
            voiceml_route_boom,
            create=True,
        ):
            self.app.write(
                {
                    "app_type": "method",
                    "method_model_id": self.env.ref("base.model_res_partner").id,
                    "method_name": "voiceml_route_boom",
                }
            )
            with self.assertLogs(level="ERROR"):
                self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_method(self):
        def voiceml_route_hello(self, params):
            from ..tools.markup import E

            return E("Say", f"Hello {params['From']}")

        with patch.object(
            type(self.env["res.partner"]),
            "voiceml_route_hello",
            voiceml_route_hello,
            create=True,
        ):
            self.app.write(
                {
                    "app_type": "method",
                    "method_model_id": self.env.ref("base.model_res_partner").id,
                    "method_name": "voiceml_route_hello",
                }
            )
            self.assertEqual(self.render()[0].text, "Hello +15005550100")

    def test_markup_limits(self):
        """No value or document larger than a call can take (64 KB)."""
        self.app.markup = (
            "<Response><Say>{{ 'ab' * 3 }} {{ 2 ** 10 }} {{ 3 * 4 }}</Say></Response>"
        )
        self.assertEqual(self.render()[0].text, "ababab 1024 12")
        for markup in (
            "<Response><Say>{{ 'x' * 200000 }}</Say></Response>",
            "<Response><Say>{{ [1] * 100000 }}</Say></Response>",
            "<Response><Say>{{ 10 ** 100000 }}</Say></Response>",
            "<Response><Say>{{ lipsum(1000) }}</Say></Response>",
            "<Response>{% for i in range(70000) %}<Pause/>{% endfor %}</Response>",
        ):
            self.app.markup = markup
            # refused, and the caller gets a hang-up, not an error
            with self.subTest(markup=markup), self.assertLogs(level="WARNING"):
                self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_python_document_limit(self):
        self.app.write(
            {"app_type": "python", "code": "response = E('Say', 'x' * 70000)"}
        )
        with self.assertLogs(
            "odoo.addons.voiceml_connector.controllers.main", "WARNING"
        ):
            self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_only_system_administrators_write_python_code(self):
        admin = new_test_user(
            self.env,
            "vml_app_admin",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        apps = self.env["voiceml.app"].with_user(admin)
        code = "response = E('Hangup')"
        with self.assertRaisesRegex(AccessError, "Only system administrators"):
            apps.create({"name": "P", "app_type": "python", "code": code})
        mine = apps.create({"name": "M", "markup": "<Response/>"})
        mine.markup = "<Response><Hangup/></Response>"  # markup stays theirs
        with self.assertRaisesRegex(AccessError, "Only system administrators"):
            mine.write({"app_type": "python", "code": code})
        # a Python app a system administrator wrote stays theirs to use
        self.app.write({"app_type": "python", "code": code})
        theirs = self.app.with_user(admin)
        self.assertEqual(theirs.code, code)
        theirs.write({"name": "Renamed", "code": code})  # the same code
        with self.assertRaisesRegex(AccessError, "Only system administrators"):
            theirs.code = "response = E('Say', 'Hi')"
        self.assertEqual([e.tag for e in self.render()], ["Hangup"])

    def test_a_concurrency_error_in_a_method_app_is_retried(self):
        """Odoo runs the request again rather than the caller hearing a hang-up."""

        def voiceml_route_conflict(self, params):
            raise SerializationFailure()

        with patch.object(
            type(self.env["res.partner"]),
            "voiceml_route_conflict",
            voiceml_route_conflict,
            create=True,
        ):
            self.app.write(
                {
                    "app_type": "method",
                    "method_model_id": self.env.ref("base.model_res_partner").id,
                    "method_name": "voiceml_route_conflict",
                }
            )
            with self.assertRaises(SerializationFailure):
                VoiceMLWebhooks()._render_app(self.env, self.app, {})

    def test_control_characters_in_fields_are_dropped(self):
        self.app.markup = "<Response><Say>Hi {{ params.CallerName }}</Say></Response>"
        self.assertEqual(self.render(CallerName="A\x01B\x0b")[0].text, "Hi AB")

    def test_foreign_app(self):
        other = self.env["res.company"].create({"name": "Other"})
        app = self.env["voiceml.app"].create(
            {"name": "X", "company_id": other.id, "markup": "<Response/>"}
        )
        self.assertEqual(self.render(f"/voiceml/webhook/app/{app.id}")[0].tag, "Hangup")


@tagged("post_install", "-at_install")
class TestAudioRoute(VoiceMLHttpCase):
    def test_audio(self):
        user = new_test_user(
            self.env,
            "vml_listen",
            password="vml_listen123",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        new_test_user(
            self.env,
            "vml_other",
            password="vml_other123",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        call = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 1),
                "company_id": self.company.id,
                "direction": "inbound",
                "user_id": user.id,
                "recording_sid": sid("RE", 1),
            }
        )

        def handler(request):
            if request.url.path.endswith(f"{sid('RE', 1)}.wav"):
                return (
                    json_response({}, 410)
                    if self.gone
                    else httpx.Response(200, content=b"RIFF")
                )
            return json_response({}, 404)

        self.authenticate("vml_other", "vml_other123")
        with self.assertLogs("odoo.http", "WARNING"):
            self.assertEqual(
                self.url_open(f"/voiceml/audio/{call.id}/recording").status_code, 403
            )
        self.authenticate("vml_listen", "vml_listen123")
        self.gone = False
        with self.mock_api(handler):
            response = self.url_open(f"/voiceml/audio/{call.id}/recording")
        self.assertEqual((response.status_code, response.content), (200, b"RIFF"))
        self.gone = True
        with self.mock_api(handler):
            self.assertEqual(
                self.url_open(f"/voiceml/audio/{call.id}/recording").status_code, 410
            )
        self.assertEqual(
            self.url_open(f"/voiceml/audio/{call.id}/voicemail").status_code, 404
        )
        self.assertEqual(
            self.url_open(f"/voiceml/audio/{call.id + 99}/voicemail").status_code, 404
        )
        conference = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 3),
                "company_id": self.company.id,
                "direction": "internal",
                "user_id": user.id,
                "conference_recording_sid": sid("RE", 1),
            }
        )
        self.gone = False
        with self.mock_api(handler):
            response = self.url_open(
                f"/voiceml/audio/{conference.id}/conference_recording"
            )
        self.assertEqual((response.status_code, response.content), (200, b"RIFF"))

    def test_audio_limits_errors_and_ring_members(self):
        member = new_test_user(
            self.env,
            "vml_member",
            password="vml_member123",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        call = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 2),
                "company_id": self.company.id,
                "direction": "inbound",
                "ring_user_ids": [Command.set(member.ids)],
                "voicemail_sid": sid("RE", 2),
            }
        )
        url = f"/voiceml/audio/{call.id}/voicemail"
        self.authenticate("vml_member", "vml_member123")
        with self.mock_api(lambda request: httpx.Response(200, content=b"RIFF")):
            response = self.url_open(url)
            self.assertEqual(
                (response.status_code, response.content),
                (200, b"RIFF"),
                "a ring group member hears the group's voicemail",
            )
            self.env["ir.config_parameter"].sudo().set_param(
                "voiceml_connector.max_recording_bytes", 3
            )
            response = self.url_open(url)
        self.assertEqual(
            (response.status_code, response.text),
            (413, "This recording is too large to play here."),
        )
        with self.mock_api(lambda request: json_response({"code": 20404}, 404)):
            response = self.url_open(url)
        self.assertEqual(
            (response.status_code, response.text),
            (410, "This recording is gone from the provider."),
        )
        with (
            self.mock_api(lambda request: json_response({"message": "down"}, 500)),
            self.assertLogs("odoo.addons.voiceml_connector", "WARNING"),
        ):
            response = self.url_open(url)
        self.assertEqual(
            (response.status_code, response.text),
            (502, "The provider did not deliver this recording."),
        )

from xml.etree import ElementTree as ET

from odoo.tests import BaseCase, tagged

from ..tools.markup import E, response


@tagged("post_install", "-at_install")
class TestMarkup(BaseCase):
    def test_document(self):
        xml = response(
            E("Say", "Hi <there> & bye"),
            E("Dial", E("Number", "+15005550006", url=None), timeout=20, record=False),
        )
        self.assertTrue(xml.startswith(b"<?xml version='1.0' encoding='utf-8'?>"))
        root = ET.fromstring(xml)
        self.assertEqual(root.tag, "Response")
        say, dial = list(root)
        self.assertEqual(say.text, "Hi <there> & bye")
        self.assertEqual(dial.attrib, {"timeout": "20", "record": "false"})
        self.assertEqual(dial[0].attrib, {})
        self.assertEqual(dial[0].text, "+15005550006")

    def test_hostile_text_stays_text(self):
        hostile = '"/><Hangup/><Say a="\x00\x1b'
        root = ET.fromstring(response(E("Say", hostile, voice=hostile)))
        self.assertEqual(len(root), 1)
        self.assertEqual(root[0].text, '"/><Hangup/><Say a="')
        self.assertEqual(root[0].get("voice"), '"/><Hangup/><Say a="')

    def test_booleans_and_empty(self):
        self.assertEqual(E("X", flag=True).get("flag"), "true")
        self.assertEqual(ET.fromstring(response()).tag, "Response")

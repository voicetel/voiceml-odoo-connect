import ast
from pathlib import Path

import polib

from odoo.tests import BaseCase, tagged

MODULE = Path(__file__).parents[1]
TEMPLATE = MODULE / "i18n" / f"{MODULE.name}.pot"


def translated_messages(source):
    """The literal messages Python code passes to ``_()`` or ``env._()``."""
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        message = node.args[0]
        if (
            name in ("_", "_lt")
            and isinstance(message, ast.Constant)
            and isinstance(message.value, str)
        ):
            yield message.value


@tagged("post_install", "-at_install")
class TestTranslationTemplate(BaseCase):
    def test_extraction(self):
        source = (
            "raise UserError(self.env._('Split ' 'message %s', name))\n"
            "title = _('Title')\n"
            "plain = str('Not translated')\n"
        )
        self.assertEqual(
            set(translated_messages(source)), {"Split message %s", "Title"}
        )

    def test_python_messages_are_in_the_template(self):
        """A message added in code is exported to the template with it."""
        template = {entry.msgid for entry in polib.pofile(str(TEMPLATE))}
        messages = {
            message
            for path in MODULE.rglob("*.py")
            if "tests" not in path.relative_to(MODULE).parts
            for message in translated_messages(path.read_text(encoding="utf-8"))
        }
        self.assertTrue(messages, "no translatable message found in the code")
        self.assertFalse(
            messages - template,
            f"Export {TEMPLATE.name} again: it lacks messages of the code.",
        )

"""Build TwiML documents. Markup is only ever made here, with xml.etree."""

import re
from xml.etree import ElementTree as ET

# characters XML 1.0 cannot carry; ElementTree would emit them unescaped
_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def clean(value):
    """``value`` without the characters XML 1.0 cannot carry."""
    return _INVALID.sub("", value)


def E(tag, *children, **attrs):
    """An element: str children become text, None attrs drop, bools true/false."""
    element = ET.Element(tag)
    for name, value in attrs.items():
        if value is None:
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        element.set(name, clean(str(value)))
    for child in children:
        if isinstance(child, str):
            element.text = (element.text or "") + clean(child)
        elif child is not None:
            element.append(child)
    return element


def response(*verbs):
    """The serialized <Response> document, UTF-8 with an XML declaration."""
    return ET.tostring(E("Response", *verbs), encoding="utf-8", xml_declaration=True)

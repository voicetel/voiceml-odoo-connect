import ast
import glob
import os
import re
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urlsplit

from odoo import release
from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_path

from .common import VoiceMLHttpCase

MODULES = ("voiceml_connector", "voiceml_crm", "voiceml_twilio_phone")
CSS_URL = re.compile(r"url\(\s*(['\"]?)([^)'\"]+)\1\s*\)", re.IGNORECASE)


def _root(module):
    return os.path.dirname(file_path(f"{module}/__manifest__.py"))


def _description(module):
    return os.path.join(_root(module), "static", "description")


def _manifest(module):
    with open(file_path(f"{module}/__manifest__.py"), encoding="utf-8") as stream:
        return ast.literal_eval(stream.read())


def _items(value):
    if not value:
        return []
    return [value] if isinstance(value, str) else value


def _local_target(test, base, value, allow_external=False):
    if not value or value.startswith("data:"):
        return None
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or value.startswith("//"):
        if allow_external:
            return None
        raise AssertionError(f"External store resource: {value}")
    path = unquote(parts.path)
    if not path or path.startswith("/") or ".." in path.split("/"):
        raise AssertionError(f"Invalid local store resource: {value}")
    base = os.path.realpath(base)
    target = os.path.realpath(os.path.join(base, path))
    if os.path.commonpath((base, target)) != base:
        raise AssertionError(f"Store resource escapes its directory: {value}")
    return target


class _Resources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.resources = []
        self.links = []
        self.styles = []
        self.text = []
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        rel = attrs.get("rel", "").lower()
        for attr in ("src", "data"):
            if attrs.get(attr):
                self.resources.append(attrs[attr])
        if (
            tag == "link"
            and attrs.get("href")
            and any(kind in rel for kind in ("stylesheet", "icon", "preload", "font"))
        ):
            self.resources.append(attrs["href"])
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "style":
            self._in_style = True

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_style:
            self.styles.append(data)
        else:
            self.text.append(data)


def _check_css(test, base, text, targets):
    for match in CSS_URL.finditer(text):
        target = _local_target(test, base, match.group(2).strip())
        if target is not None:
            test.assertTrue(os.path.isfile(target), f"Missing CSS resource: {target}")
            targets.add(target)


def _check_description(test, module):
    description = _description(module)
    index = os.path.join(description, "index.html")
    test.assertTrue(os.path.isfile(index), f"Missing store page: {index}")
    with open(index, encoding="utf-8") as stream:
        html = stream.read()
    parser = _Resources()
    parser.feed(html)
    targets = {index}
    for value in parser.resources:
        target = _local_target(test, description, value)
        if target is not None:
            test.assertTrue(os.path.isfile(target), f"Missing store resource: {target}")
            targets.add(target)
    for value in parser.links:
        if value.startswith("#"):
            continue
        target = _local_target(test, description, value, allow_external=True)
        if target is not None:
            test.assertTrue(os.path.isfile(target), f"Broken store link: {target}")
    css = os.path.join(description, "listing.css")
    test.assertTrue(os.path.isfile(css), f"Missing store stylesheet: {css}")
    targets.add(css)
    icon = os.path.join(description, "icon.png")
    test.assertTrue(os.path.isfile(icon), f"Missing store icon: {icon}")
    targets.add(icon)
    _check_css(test, description, "".join(parser.styles), targets)
    checked_css = set()
    while True:
        pending = {
            path
            for path in targets
            if path.endswith(".css") and path not in checked_css
        }
        if not pending:
            break
        for path in pending:
            checked_css.add(path)
            with open(path, encoding="utf-8") as stream:
                _check_css(test, os.path.dirname(path), stream.read(), targets)
    return targets


def _check_sanitised(test, module):
    """The store keeps the body: no style block, and it invalidates outside links."""
    with open(
        os.path.join(_description(module), "index.html"), encoding="utf-8"
    ) as stream:
        parser = _Resources()
        parser.feed(stream.read())
    test.assertFalse(
        "".join(parser.styles).strip(),
        f"{module}: the store drops <style>; use classes and style attributes",
    )
    text = " ".join("".join(parser.text).split())
    for link in parser.links:
        parts = urlsplit(link)
        if parts.scheme not in ("http", "https"):
            continue
        address = link.split("://", 1)[1]
        test.assertIn(
            address, text, f"{module}: {link} is not written out beside its link"
        )
    packages = (_manifest(module).get("external_dependencies") or {}).get("python")
    for package in packages or ():
        test.assertIn(
            package, text, f"{module}: the page does not name the package {package}"
        )
    test.assertNotIn("requirements.txt", text, f"{module}: not in a store download")


def _check_manifest(test, module):
    manifest = _manifest(module)
    root = _root(module)
    test.assertTrue(manifest.get("name"), f"Missing name in {module}")
    test.assertTrue(
        str(manifest.get("version", "")).startswith(release.major_version + "."),
        f"Wrong version series in {module}: {manifest.get('version')}",
    )
    test.assertTrue(manifest.get("license"), f"Missing licence in {module}")
    test.assertTrue(manifest.get("support"), f"Missing support address in {module}")
    images = _items(manifest.get("images"))
    test.assertTrue(images, f"Missing store images in {module}")
    for image in images:
        test.assertTrue(
            os.path.isfile(os.path.join(root, image)),
            f"Missing manifest image in {module}: {image}",
        )
    for data in _items(manifest.get("data")):
        test.assertTrue(
            os.path.exists(os.path.join(root, data)),
            f"Missing manifest data file in {module}: {data}",
        )
    for patterns in (manifest.get("assets") or {}).values():
        for pattern in _items(patterns):
            prefix = f"{module}/"
            relative = pattern[len(prefix) :] if pattern.startswith(prefix) else pattern
            matches = glob.glob(os.path.join(root, relative), recursive=True)
            test.assertTrue(matches, f"Missing asset pattern in {module}: {pattern}")


@tagged("post_install", "-at_install")
class TestStoreMetadata(TransactionCase):
    def test_manifest_metadata(self):
        for module in MODULES:
            _check_manifest(self, module)

    def test_static_description_resources(self):
        for module in MODULES:
            _check_description(self, module)

    def test_description_survives_the_store(self):
        for module in MODULES:
            _check_sanitised(self, module)


@tagged("post_install", "-at_install")
class TestStoreMetadataHttp(VoiceMLHttpCase):
    def test_static_description_http(self):
        for module in MODULES:
            for path in sorted(_check_description(self, module)):
                relative = os.path.relpath(path, _description(module))
                url = f"/{module}/static/description/{quote(relative, safe='/')}"
                response = self.url_open(url)
                self.assertEqual(response.status_code, 200, url)
                content_type = response.headers.get("Content-Type", "")
                expected = {
                    ".html": "text/html",
                    ".css": "text/css",
                    ".png": "image/png",
                }.get(os.path.splitext(relative)[1])
                if expected:
                    self.assertIn(expected, content_type, url)

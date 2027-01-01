"""The production images consume reviewed, hash-locked inputs."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_relay_image_uses_locked_inputs() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert (
        len(
            re.findall(r"^FROM python:3\.12-slim@sha256:[0-9a-f]{64}", dockerfile, re.M)
        )
        == 2
    )
    assert (
        "pip install --no-cache-dir --require-hashes -r build-requirements.txt"
        in dockerfile
    )
    assert (
        "pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt"
        in dockerfile
    )
    assert "pip install --no-cache-dir --no-deps /dist/*.whl" in dockerfile
    assert "pip check" in dockerfile
    for name in ("requirements.txt", "build-requirements.txt"):
        text = (ROOT / name).read_text()
        packages = re.findall(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", text, re.M)
        assert packages, name
        for package, version in packages:
            assert version and not any(c in version for c in "<>~="), (
                name,
                package,
                version,
            )
        assert text.count("--hash=sha256:") >= len(packages), name
    assert "hatchling==" in (ROOT / "build-requirements.txt").read_text()


def test_odoo_image_uses_locked_inputs() -> None:
    root = ROOT.parent
    if not (root / "docker" / "odoo" / "Dockerfile").exists():
        pytest.skip("the Odoo Dockerfile is not beside the relay in this checkout")
    dockerfile = (root / "docker" / "odoo" / "Dockerfile").read_text()
    assert re.search(
        r"^FROM odoo:(?:19\.0|20\.0)@sha256:[0-9a-f]{64}$", dockerfile, re.M
    )
    assert "COPY odoo-requirements.txt" in dockerfile
    assert "--require-hashes -r /tmp/odoo-requirements.txt" in dockerfile
    text = (root / "docker" / "odoo" / "odoo-requirements.txt").read_text()
    assert "voiceml==0.9.9" in text
    assert "typing-extensions==" in text
    assert "setuptools==84.1.0" in text
    assert text.count("--hash=sha256:") >= 3

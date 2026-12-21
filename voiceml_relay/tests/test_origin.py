"""Only an http(s) origin with a real host is a URL of Odoo."""

import httpx
import pytest
from voiceml_relay.config import ConfigError, load
from voiceml_relay.origin import is_origin

LABEL = "a" * 63

ORIGINS = [
    "http://odoo",
    "http://odoo:8069",
    "https://odoo.example.com",
    "https://odoo.example.com:65535",
    "https://odoo.example.com.",
    "https://ODOO.Example.com",
    "https://my-odoo.example.com",
    "https://xn--bcher-kva.example",
    "https://bücher.example",
    "http://3com.example",
    "http://my_project_odoo_1:8069",
    f"http://{LABEL}.example",
    "http://127.0.0.1:8069",
    "http://[::1]:8069",
    "https://[2001:db8::1]",
    "https://[::ffff:10.0.0.1]",
]
OTHERS = [
    "",
    "odoo:8069",
    "//odoo",
    "ftp://odoo",
    "http://",
    "http://:8069",
    # a name that is none
    "http://odoo\\evil",
    "http://odoo\\@evil",
    "http://odoo%0a.evil",
    "http://odoo%2eevil",
    "http://odoo..evil",
    "http://.odoo",
    "http://.",
    "http://-odoo",
    "http://odoo-",
    "http://odoo-.example",
    "http://a.-b.example",
    "http://odoo_",
    "http://_odoo",
    "http://od oo",
    "http://odoo\n",
    "http://odoo\x00",
    "http://odoo\x7f",
    "http://odoo\u200b",
    "http://odoo\u3002\u3002evil",
    "http://odoo,evil",
    "http://odoo;evil",
    "http://o*o",
    f"http://a{LABEL}.example",
    "http://" + ".".join([LABEL] * 4) + ".example",
    # an address that is none
    "http://1.2.3.999",
    "http://1.2.3",
    "http://example.1",
    "http://[::1",
    "http://::1",
    "http://[]",
    "http://[::g]",
    "http://[1.2.3.4]:x",
    "http://[fe80::1%25eth0]",
    "http://[::1]x",
    # more than an origin, or a port that is none
    "http://user:pw@odoo",
    "http://user@odoo",
    "http://@odoo",
    "http://odoo/x",
    "http://odoo?",
    "http://odoo#top",
    "http://odoo:",
    "http://odoo:0",
    "http://odoo:65536",
    "http://odoo:12x",
    "http://odoo:\u0661",
]


@pytest.mark.parametrize("url", ORIGINS)
def test_origins(url: str) -> None:
    assert is_origin(url)
    config = load({"RELAY_ODOO_URL": url, "RELAY_ODOO_API_KEY": "k"})
    assert config.odoo_url == url
    request = httpx.URL(f"{config.odoo_url}/json/2/model/method")
    assert request.host and request.path == "/json/2/model/method"
    assert not request.userinfo and not request.query


@pytest.mark.parametrize("url", OTHERS)
def test_others_stop_the_relay_at_startup(url: str) -> None:
    assert not is_origin(url)
    with pytest.raises(ConfigError, match="RELAY_ODOO_URL must be an http"):
        load({"RELAY_ODOO_URL": url, "RELAY_ODOO_API_KEY": "k"})

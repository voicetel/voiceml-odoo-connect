"""The language callers hear: built-in prompts, and the voice that reads them.

Odoo translates the built-in prompts through ``env._`` in the environment's
language. The add-on ships those translations for a few languages only; a
company speaking any other language keeps English prompts and an English voice,
rather than a French voice reading English text.
"""

from odoo.tools.translate import code_translations

from .markup import E

# context key: the BCP-47 tag every <Say> built from the environment carries
LANGUAGE_KEY = "voiceml_language"
# Odoo language (or its base) -> the tag the providers' voices know; the add-on
# ships the prompts' translations for exactly these (i18n/<base>.po, pt_BR.po)
SPOKEN_TAGS = {
    "es": "es-ES",
    "fr": "fr-FR",
    "fr_CA": "fr-CA",
    "de": "de-DE",
    "it": "it-IT",
    "nl": "nl-NL",
    "pt_BR": "pt-BR",
}
# the module's .po files (i18n/<name>.po)
SHIPPED = ("es", "fr", "de", "it", "nl", "pt_BR")


def spoken_tag(code):
    """The voice language for an Odoo language code, or None for English prompts.

    Spanish outside Spain is read as Mexican Spanish, the Latin American voice
    both providers have. Portuguese other than Brazil's has no translations.
    """
    if not code:
        return None
    if code in SPOKEN_TAGS:
        return SPOKEN_TAGS[code]
    base = code.split("_")[0]
    if base == "es" and code != "es_ES":
        return "es-MX"
    if base == "pt":
        return None
    return SPOKEN_TAGS.get(base)


def say(env, text, **attrs):
    """A <Say> in the environment's spoken language (see res.company)."""
    attrs.setdefault("language", env.context.get(LANGUAGE_KEY))
    return E("Say", text, **attrs)


def spoken_text(env, value, default):
    """What a caller hears for a stored text with a translatable default.

    ``default(env)`` gives the default in ``env``'s language. A text left at
    its default, in English or in any shipped language (a record made before
    the company chose or changed its language, or made from another company),
    is spoken in ``env``'s language.
    """
    value = (value or "").strip()
    if not value or value in _defaults(env, default):
        return default(env)
    return value


def _defaults(env, default):
    english = default(env(context=dict(env.context, lang="en_US")))
    known = {english}
    for lang in SHIPPED:
        found = code_translations.get_python_translations("voiceml_connector", lang)
        known.add(found.get(english, english))
    return known

{
    "name": "VoiceML Twilio Browser Phone",
    "summary": "Twilio's Voice JavaScript SDK for the VoiceML browser phone",
    "version": "19.0.2.0.0",
    "category": "Productivity",
    "website": "https://github.com/voicetel/voiceml-odoo-connect",
    "author": "VoiceTel Communications",
    "license": "Other proprietary",
    "installable": True,
    "depends": ["voiceml_connector"],
    "assets": {
        "web.assets_backend": ["voiceml_twilio_phone/static/src/**/*"],
        "web.assets_unit_tests": ["voiceml_twilio_phone/static/tests/**/*"],
    },
}

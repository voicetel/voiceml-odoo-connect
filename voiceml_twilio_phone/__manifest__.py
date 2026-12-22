{
    "name": "VoiceML/TwiML Phone",
    "summary": "Twilio's Voice JavaScript SDK for the connector's browser phone",
    "version": "20.0.2.3.0",
    "category": "Productivity",
    "website": "https://github.com/voicetel/voiceml-odoo-connect",
    "author": "VoiceTel Communications",
    "license": "Other proprietary",
    "support": "support@voicetel.com",
    "images": [
        "static/description/images/phone-active-call.png",
        "static/description/images/phone-keypad.png",
        "static/description/images/incoming-call.png",
    ],
    "installable": True,
    "depends": ["voiceml_connector"],
    "assets": {
        "web.assets_backend": ["voiceml_twilio_phone/static/src/**/*"],
        "web.assets_unit_tests": ["voiceml_twilio_phone/static/tests/**/*"],
    },
}

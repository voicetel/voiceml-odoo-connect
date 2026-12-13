{
    "name": "VoiceML Twilio Browser Phone",
    "summary": "Twilio browser transport for the VoiceML phone",
    "version": "19.0.1.0.0",
    "category": "Productivity",
    "website": "https://github.com/voicetel/voiceml-odoo-connect",
    "author": "VoiceTel Communications",
    "license": "Other proprietary",
    "installable": True,
    "depends": ["voiceml_connector"],
    "data": [
        "security/ir.model.access.csv",
        "security/voiceml_rules.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web.assets_backend": ["voiceml_twilio_phone/static/src/**/*"],
        "web.assets_unit_tests": ["voiceml_twilio_phone/static/tests/**/*"],
    },
}

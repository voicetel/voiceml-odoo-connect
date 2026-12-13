{
    "name": "VoiceML Twilio Browser Phone",
    "summary": "Twilio browser transport for the VoiceML phone",
    "version": "19.0.1.0.0",
    "category": "Productivity",
    "website": "https://github.com/voicetel/voiceml-odoo",
    "author": "VoiceTel Communications",
    "license": "Other proprietary",
    "installable": True,
    "depends": ["voiceml_connector"],
    "data": ["views/res_config_settings_views.xml"],
    "assets": {
        "web.assets_backend": [
            "voiceml_twilio_phone/static/src/webphone.esm.js",
            "voiceml_twilio_phone/static/src/webphone.xml",
        ],
    },
}

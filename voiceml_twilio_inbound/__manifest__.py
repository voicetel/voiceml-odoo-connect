{
    "name": "VoiceML Twilio Incoming Calls",
    "summary": "Ring the Twilio browser phone alongside a user's forwarding number",
    "version": "19.0.1.0.0",
    "category": "Productivity",
    "website": "https://github.com/voicetel/voiceml-odoo-connect",
    "author": "VoiceTel Communications",
    "license": "Other proprietary",
    "installable": True,
    "depends": ["voiceml_twilio_phone"],
    "data": ["views/res_users_views.xml"],
    "assets": {
        "web.assets_backend": ["voiceml_twilio_inbound/static/src/**/*"],
        "web.assets_unit_tests": ["voiceml_twilio_inbound/static/tests/**/*"],
    },
}

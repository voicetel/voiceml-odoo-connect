{
    "name": "VoiceML Connector",
    "summary": "Calls, a browser phone, SMS and AI voice agents on VoiceTel VoiceML",
    "version": "19.0.2.43.0",
    "category": "Productivity",
    "website": "https://github.com/voicetel/voiceml-odoo-connect",
    "author": "VoiceTel Communications",
    "license": "Other proprietary",
    "application": True,
    "installable": True,
    "depends": ["base", "bus", "mail", "phone_validation", "rpc", "sms", "web"],
    "external_dependencies": {
        "python": ["httpx>=0.27", "packaging", "phonenumbers", "voiceml>=0.9.9"]
    },
    "data": [
        "security/voiceml_groups.xml",
        "security/ir.model.access.csv",
        "security/voiceml_rules.xml",
        "data/voiceml_users.xml",
        "data/voiceml_agent_tools.xml",
        "data/voiceml_cron.xml",
        "views/res_config_settings_views.xml",
        "views/voiceml_views.xml",
        "views/voiceml_queue_views.xml",
        "views/voiceml_agent_views.xml",
        "views/voiceml_menu_views.xml",
        "views/res_users_views.xml",
        "views/voiceml_call_views.xml",
        "views/voiceml_sip_views.xml",
        "views/voiceml_sip_trunk_views.xml",
        "views/sms_views.xml",
    ],
    "assets": {
        # the RTC SDK in static/lib is loaded on demand by the phone
        "web.assets_backend": ["voiceml_connector/static/src/**/*"],
        "web.assets_unit_tests": ["voiceml_connector/static/tests/**/*"],
    },
}

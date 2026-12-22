{
    "name": "VoiceML CRM",
    "summary": "Link VoiceML calls to CRM leads and opportunities",
    "version": "20.0.1.1.0",
    "category": "Sales/CRM",
    "website": "https://github.com/voicetel/voiceml-odoo-connect",
    "author": "VoiceTel Communications",
    "license": "Other proprietary",
    "support": "support@voicetel.com",
    "images": [
        "static/description/images/crm-lead.png",
        "static/description/images/call-log.png",
        "static/description/images/contact.png",
    ],
    "installable": True,
    "depends": ["crm", "voiceml_connector"],
    "data": ["views/crm_lead_views.xml", "views/voiceml_call_views.xml"],
}

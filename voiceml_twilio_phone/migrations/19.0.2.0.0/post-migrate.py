def migrate(cr, version):
    """The dial tickets are the connector's now: the old table goes."""
    if version:
        cr.execute('DROP TABLE IF EXISTS "voiceml_twilio_call" CASCADE')

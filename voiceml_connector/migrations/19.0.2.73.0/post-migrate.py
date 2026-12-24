def migrate(cr, version):
    """Mark when agent calls started to get a relay secret (``relay_binding``).

    A call logged before this upgrade has none and may still start its relay
    session without one; any call logged after it must carry its own. A fresh
    install records nothing, so no call is exempt there.
    """
    if not version:
        return
    cr.execute(
        """
        INSERT INTO ir_config_parameter (key, value, create_date, write_date)
        VALUES (
            'voiceml_connector.relay_binding_since',
            (now() AT TIME ZONE 'utc')::timestamp(0)::text,
            now() AT TIME ZONE 'utc',
            now() AT TIME ZONE 'utc'
        )
        ON CONFLICT (key) DO NOTHING
        """
    )

def migrate(cr, version):
    """Let the colleague an internal call rang read it.

    The record rule is loaded with noupdate, so an upgrade keeps the domain
    the database was installed with; this brings it to the current one.
    """
    if not version:
        return
    # raw SQL: a migration runs before the registry is usable for this rule
    cr.execute(
        """
        UPDATE ir_rule
           SET domain_force = %s
         WHERE id = (
               SELECT res_id
                 FROM ir_model_data
                WHERE module = 'voiceml_connector'
                  AND name = 'rule_call_own'
                  AND model = 'ir.rule')
        """,
        (
            "['|', '|', '|', ('user_id', '=', user.id), "
            "('handoff_target_id', '=', user.id), "
            "('peer_user_id', '=', user.id), "
            "('ring_user_ids', 'in', user.ids)]",
        ),
    )

def migrate(cr, version):
    """Leave one default caller ID per company before adding the unique index.

    The old Python constraint could be bypassed by concurrent transactions.
    A validated row wins over an unvalidated one; otherwise the oldest row
    stays. The module update then creates the partial unique index.
    """
    if not version:
        return
    cr.execute("SELECT to_regclass('voiceml_caller_id')")
    if not cr.fetchone()[0]:
        return
    cr.execute(
        """
        WITH ranked AS (
            SELECT id,
                   row_number() OVER (
                       PARTITION BY company_id
                       ORDER BY (state = 'validated') DESC, id
                   ) AS position
              FROM voiceml_caller_id
             WHERE is_default
        )
        UPDATE voiceml_caller_id AS caller
           SET is_default = FALSE
          FROM ranked
         WHERE caller.id = ranked.id
           AND ranked.position > 1
        """
    )

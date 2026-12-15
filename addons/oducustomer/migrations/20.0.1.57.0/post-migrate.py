def migrate(cr, version):
    # Older deliveries only retained their latest SMTP result. A pending
    # retry retained the refusal but lost the previous attempt's timestamps.
    cr.execute("""
        INSERT INTO oducustomer_delivery_attempt
            (delivery_id, number, started_at, ended_at, outcome, smtp_code, reason)
        SELECT id, COALESCE(smtp_retry_count, 0) + 1, claimed_at, finished_at, state,
               smtp_code, COALESCE(NULLIF(smtp_reason, ''), detail)
          FROM oducustomer_delivery WHERE state IN ('sending', 'accepted', 'failed', 'unknown')
        UNION ALL
        SELECT id, smtp_retry_count, NULL, NULL, 'failed', smtp_code, smtp_reason
          FROM oducustomer_delivery WHERE state IN ('pending', 'claimed', 'skipped')
             AND smtp_retry_count > 0 AND smtp_code BETWEEN 400 AND 499
        ON CONFLICT (delivery_id, number) DO NOTHING
    """)

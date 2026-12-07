def migrate(cr, version):
    # At a delay the old cursor already points to the destination. For a closed
    # time window the visit is written only on exit. A later write on the journey
    # than on the preceding visit distinguishes entry into the window.
    cr.execute("""
        WITH candidates AS (
            SELECT j.id, CASE
                WHEN j.state IN ('sending','review','draft') THEN d.step_sequence
                WHEN j.state='batch' OR j.wait_deadline IS NOT NULL THEN j.position+1
                WHEN c.revision->j.position->>'kind'='window'
                     AND j.due > j.write_date
                     AND (v.id IS NULL AND j.write_date IS DISTINCT FROM j.create_date
                          OR j.write_date > v.create_date)
                    THEN j.position+1
                WHEN v.outcome='visited' AND c.revision->(v.position-1)->>'kind'='wait'
                    THEN v.position
                WHEN v.id IS NULL AND j.position>0
                     AND c.revision->(j.position-1)->>'kind'='wait'
                     AND NOT (c.revision->(j.position-1) ? 'label')
                    THEN j.position
            END AS step
            FROM oducustomer_journey j
            JOIN oducustomer_campaign c ON c.id=j.campaign_id
            LEFT JOIN LATERAL (
                SELECT id, position, outcome, create_date FROM oducustomer_visit
                WHERE journey_id=j.id ORDER BY position DESC, id DESC LIMIT 1
            ) v ON true
            LEFT JOIN LATERAL (
                SELECT step_sequence FROM oducustomer_delivery
                WHERE journey_id=j.id ORDER BY id DESC LIMIT 1
            ) d ON j.state IN ('sending','review','draft')
            WHERE j.state IN ('waiting','sending','review','draft','batch')
        )
        UPDATE oducustomer_journey j SET parked_step=c.step
        FROM candidates c WHERE j.id=c.id AND c.step IS NOT NULL
    """)

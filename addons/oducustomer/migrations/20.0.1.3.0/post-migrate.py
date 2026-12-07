def migrate(cr, version):
    # Published wait paths have unique names. Separate the timeout by outcome
    # even when a named path is called "Timeout" or shares its destination.
    cr.execute("""
        WITH waits AS (
            SELECT v.id, v.outcome, v.route_name, c.revision->(v.position-1) AS step
              FROM oducustomer_visit v
              JOIN oducustomer_journey j ON j.id=v.journey_id
              JOIN oducustomer_campaign c ON c.id=j.campaign_id
             WHERE v.branch_port IS NULL AND v.outcome IN ('matched','timeout')
               AND c.revision->(v.position-1)->>'kind'='until'
        ), ports AS (
            SELECT id, CASE WHEN outcome='timeout' THEN 'timeout'
                            WHEN NOT (step ? 'wait_paths') THEN 'matched'
                            ELSE (SELECT path->>'port' FROM jsonb_array_elements(step->'wait_paths') path
                                   WHERE path->>'name'=route_name)
                       END AS port
              FROM waits
        )
        UPDATE oducustomer_visit v SET branch_port=p.port
          FROM ports p WHERE v.id=p.id AND p.port IS NOT NULL
    """)

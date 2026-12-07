def migrate(cr, version):
    cr.execute("""
        UPDATE oducustomer_visit SET branch_port=outcome WHERE outcome IN ('yes','no')
    """)
    # Older split visits stored the published label and destination. A custom
    # "All others" path could share both with the fallback; leave such a visit
    # unattributed rather than counting it twice or guessing its output.
    cr.execute("""
        WITH splits AS (
            SELECT v.id, v.route_name, c.revision->(v.position-1) AS step,
                   CASE WHEN v.destination=0 THEN jsonb_array_length(c.revision)
                        ELSE v.destination-1 END AS target
              FROM oducustomer_visit v
              JOIN oducustomer_journey j ON j.id=v.journey_id
              JOIN oducustomer_campaign c ON c.id=j.campaign_id
             WHERE v.outcome='routed' AND c.revision->(v.position-1)->>'kind'='split'
        ), matches AS (
            SELECT s.id, p->>'port' AS port FROM splits s,
                   jsonb_array_elements(s.step->'routes') p
             WHERE p->>'name'=s.route_name AND (s.step->>(p->>'port'))::int=s.target
        ), candidates AS (
            SELECT id, port FROM matches
            UNION ALL
            SELECT id, 'otherwise' FROM splits s
             WHERE (step->>'otherwise')::int=target AND
                   (route_name='All others' OR NOT EXISTS (SELECT 1 FROM matches m WHERE m.id=s.id))
        )
        UPDATE oducustomer_visit v SET branch_port=c.port
          FROM (SELECT id, min(port) AS port FROM candidates GROUP BY id HAVING count(*)=1) c
         WHERE v.id=c.id
    """)

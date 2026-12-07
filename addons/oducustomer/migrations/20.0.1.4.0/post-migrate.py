def migrate(cr, version):
    # Recover the actual decision, including winner rollout, from the visit.
    # Cohort visits saved the unique published name even for converging paths.
    cr.execute("""
        WITH decisions AS (
            SELECT v.id, v.route_name, v.experiment_route_id, c.revision->(v.position-1) AS step
              FROM oducustomer_visit v
              JOIN oducustomer_journey j ON j.id=v.journey_id
              JOIN oducustomer_campaign c ON c.id=j.campaign_id
             WHERE v.branch_port IS NULL AND v.outcome='routed'
               AND c.revision->(v.position-1)->>'kind' IN ('cohort','experiment')
        )
        UPDATE oducustomer_visit v SET branch_port=p->>'port'
          FROM decisions d CROSS JOIN LATERAL jsonb_array_elements(d.step->'routes') p
         WHERE v.id=d.id AND CASE WHEN d.experiment_route_id IS NULL THEN p->>'name'=d.route_name
               ELSE (d.step->'experiment_routes'->>(p->>'port'))::int=d.experiment_route_id END
    """)

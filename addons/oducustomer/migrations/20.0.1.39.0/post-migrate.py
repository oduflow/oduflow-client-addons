from odoo.addons.oducustomer.conditions import event_queue_only


def migrate(cr, version):
    cr.execute("""
        SELECT w.campaign_id,w.position,c.revision->w.position
          FROM (SELECT DISTINCT campaign_id,position FROM oducustomer_journey
                 WHERE state='waiting' AND wait_deadline IS NOT NULL) w
          JOIN oducustomer_campaign c ON c.id=w.campaign_id
    """)
    for campaign_id, position, step in cr.fetchall():
        if step and step.get("kind") == "until" and event_queue_only(step):
            cr.execute("""
                UPDATE oducustomer_journey SET wait_event_queue_only=true
                 WHERE campaign_id=%s AND position=%s AND state='waiting'
                   AND wait_deadline IS NOT NULL
            """, [campaign_id, position])

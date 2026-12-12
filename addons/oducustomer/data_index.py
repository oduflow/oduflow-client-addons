"""Private service observations of the live audience. No sample values leave SQL."""

from datetime import timedelta
from time import monotonic

from odoo import api, fields, models

from .smart_segment import walk


class DataIndex(models.Model):
    _name = "oducustomer.data.index"
    _description = "Audience data index"
    _order = "kind, event_name, name"
    _log_access = False

    kind = fields.Selection(
        [
            ("attribute", "Profile attribute"),
            ("event", "Event"),
            ("property", "Event property"),
        ],
        required=True,
        index=True,
    )
    event_name = fields.Char(string="Event")
    name = fields.Char(string="Key", required=True)
    value_types = fields.Char(string="Observed types")
    sample = fields.Char(string="Masked sample")
    observations = fields.Integer(string="Occurrences")
    people = fields.Integer(string="People")
    recent_count = fields.Integer(string="Last 24 hours")
    last_seen = fields.Datetime()
    refreshed_at = fields.Datetime()
    segment_ids = fields.Many2many("oducustomer.segment", compute="_usage")
    campaign_ids = fields.Many2many(
        "oducustomer.campaign", compute="_usage", string="Triggers and goals"
    )
    _identity = models.Constraint(
        "UNIQUE NULLS NOT DISTINCT(kind,event_name,name)", "Already indexed."
    )

    def _usage(self):
        segments = self.env["oducustomer.segment"].search([("kind", "=", "domain")])
        campaigns = self.env["oducustomer.campaign"]
        for item in self:
            item.segment_ids = segments.filtered(lambda s: item._used_by(s))
            if item.kind == "attribute":
                item.campaign_ids = campaigns.search(
                    [("trigger", "=", "date"), ("date_attribute", "=", item.name)]
                )
            elif item.kind == "event":
                item.campaign_ids = campaigns.search(
                    [
                        "|",
                        ("goal_event", "=", item.name),
                        "&",
                        ("trigger", "=", "event"),
                        ("trigger_event", "=", item.name),
                    ]
                )
            else:
                item.campaign_ids = campaigns.search(
                    [
                        ("trigger", "=", "event"),
                        ("trigger_event", "=", item.event_name),
                        ("entry_rule_ids.key", "=", item.name),
                    ]
                )

    def _used_by(self, segment):
        if self.kind == "attribute" and segment.attribute_key == self.name:
            return True
        if self.kind == "event" and segment.event_name == self.name:
            return True
        for node in walk(segment.smart_rules):
            if (
                node["kind"] == "attribute"
                and self.kind == "attribute"
                and node["key"] == self.name
            ):
                return True
            if node["kind"] == "event":
                if self.kind == "event" and node["name"] == self.name:
                    return True
                if (
                    self.kind == "property"
                    and node["name"] == self.event_name
                    and node.get("key") == self.name
                ):
                    return True
        return False

    def action_segment(self):
        self.ensure_one()
        self.check_access("read")
        if self.kind == "attribute":
            node = dict(kind="attribute", key=self.name, op="exists")
        else:
            node = dict(kind="event", name=self.event_name or self.name)
            if self.kind == "property":
                node.update(key=self.name, op="exists")
        return dict(
            type="ir.actions.act_window",
            res_model="oducustomer.segment",
            name=self.env._("New segment"),
            views=[(False, "form")],
            context=dict(
                default_kind="domain",
                default_smart_rules=dict(kind="all", children=[node]),
            ),
        )

    def _refresh(self, now):
        """Reconcile current counts atomically, retaining discontinued keys at zero."""
        self.env["oducustomer.profile"].flush_model(
            ["attributes", "write_date", "create_date"]
        )
        self.env["oducustomer.event"].flush_model(
            ["name", "payload", "create_date", "profile_id"]
        )
        self.env.cr.execute(
            """
            WITH observed(kind,event_name,name,profile_id,seen,value) AS (
                SELECT 'attribute', NULL::text, kv.key, p.id, coalesce(p.write_date,p.create_date), kv.value
                  FROM oducustomer_profile p
                  CROSS JOIN LATERAL jsonb_each(
                      CASE WHEN jsonb_typeof(p.attributes)='object' THEN p.attributes ELSE '{}'::jsonb END
                  ) kv
                UNION ALL
                SELECT 'event', NULL, e.name, e.profile_id, e.create_date, NULL::jsonb FROM oducustomer_event e
                UNION ALL
                SELECT 'property',e.name,kv.key,e.profile_id,e.create_date,kv.value
                  FROM oducustomer_event e
                  CROSS JOIN LATERAL jsonb_each(
                      CASE WHEN jsonb_typeof(e.payload)='object' THEN e.payload ELSE '{}'::jsonb END
                  ) kv
            ), indexed AS (
                INSERT INTO oducustomer_data_index
                    (kind,event_name,name,value_types,sample,people,observations,recent_count,last_seen,refreshed_at)
                SELECT kind,event_name,name,
                       coalesce(string_agg(DISTINCT jsonb_typeof(value), ', ' ORDER BY jsonb_typeof(value)), 'event'),
                       CASE max(jsonb_typeof(value))
                            WHEN 'string' THEN
                                repeat('•', greatest(1, least(8, max(length(value #>> '{}')) FILTER (WHERE jsonb_typeof(value)='string'))))
                                || CASE WHEN max(length(value #>> '{}')) FILTER (WHERE jsonb_typeof(value)='string')>8 THEN '…' ELSE '' END
                            WHEN 'number' THEN '###'
                            WHEN 'boolean' THEN '•'
                            WHEN 'object' THEN '{…}'
                            WHEN 'array' THEN '[…]'
                            WHEN 'null' THEN 'null' END,
                       count(DISTINCT profile_id),count(*),
                       count(*) FILTER (WHERE kind!='attribute' AND seen BETWEEN %s AND %s),max(seen),%s
                  FROM observed
                 WHERE length(trim(name))>0 AND octet_length(name)<=1024 AND coalesce(octet_length(event_name),0)<=1024
                 GROUP BY kind,event_name,name
                ON CONFLICT (kind,event_name,name) DO UPDATE SET
                    value_types=excluded.value_types, sample=excluded.sample, people=excluded.people,
                    observations=excluded.observations, recent_count=excluded.recent_count,
                    last_seen=greatest(excluded.last_seen,oducustomer_data_index.last_seen), refreshed_at=excluded.refreshed_at
                RETURNING id
            )
            UPDATE oducustomer_data_index i SET observations=0,people=0,recent_count=0,refreshed_at=%s
             WHERE NOT EXISTS (SELECT FROM indexed r WHERE r.id=i.id)
            """,
            [now - timedelta(days=1), now, now, now],
        )
        self.invalidate_model(flush=False)

    def _refresh_recent(self, now):
        """On quiet databases only read the indexed rolling window, never historical payloads."""
        self.env.cr.execute(
            """
            WITH recent AS MATERIALIZED (
                SELECT name,payload FROM oducustomer_event WHERE create_date BETWEEN %s AND %s
            ), counts AS (
                SELECT 'event' AS kind,NULL::text AS event_name,name,count(*) AS n FROM recent GROUP BY name
                UNION ALL
                SELECT 'property',e.name,k,count(*) FROM recent e
                  CROSS JOIN LATERAL jsonb_object_keys(
                      CASE WHEN jsonb_typeof(e.payload)='object' THEN e.payload ELSE '{}'::jsonb END
                  ) k GROUP BY e.name,k
            )
            UPDATE oducustomer_data_index i SET recent_count=coalesce(c.n,0),refreshed_at=%s
              FROM oducustomer_data_index original
              LEFT JOIN counts c ON c.kind=original.kind AND c.name=original.name
                    AND coalesce(c.event_name,'')=coalesce(original.event_name,'')
             WHERE i.id=original.id AND i.kind!='attribute'
            """,
            [now - timedelta(days=1), now, now],
        )
        self.invalidate_model(flush=False)


class AudienceRevision(models.Model):
    _name = "oducustomer.audience.revision"
    _description = "Private audience scan checkpoint"
    _log_access = False

    fingerprint = fields.Char()
    checked_at = fields.Datetime()
    counted_at = fields.Datetime()


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    def _audience_revisions(self):
        # PostgreSQL counters are hints, never predicates. A later turn sees delayed
        # statistics and periodic forced comparisons also cover resets and restores.
        self.env.cr.execute(
            """
            SELECT relname, concat_ws('/',pg_stat_get_tuples_inserted(oid),
                    pg_stat_get_tuples_updated(oid),pg_stat_get_tuples_deleted(oid))
              FROM pg_class WHERE relnamespace='public'::regnamespace
               AND relname=ANY(%s)
            """,
            [
                [
                    "oducustomer_profile",
                    "oducustomer_event",
                    "oducustomer_delivery",
                    "oducustomer_tracker",
                    self.env["oducustomer.profile"]._fields["segment_ids"].relation,
                    self.env["oducustomer.profile"]._fields["topic_ids"].relation,
                ]
            ],
        )
        revisions = dict(self.env.cr.fetchall())
        profile = revisions.get("oducustomer_profile", "")
        manual = (
            profile
            + ":"
            + revisions.get(
                self.env["oducustomer.profile"]._fields["segment_ids"].relation, ""
            )
        )
        catalog = profile + ":" + revisions.get("oducustomer_event", "")
        return catalog, manual, ":".join(revisions[k] for k in sorted(revisions))

    @api.model
    def refresh_audience(self, catalog=False):
        self._worker()
        now = fields.Datetime.now()
        data, manual, dynamic = self._audience_revisions()
        if catalog:
            self.env.cr.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext('oducustomer.data.index'))"
            )
            if self.env.cr.fetchone()[0]:
                revision = (
                    self.env["oducustomer.audience.revision"].sudo().search([], limit=1)
                )
                if not revision:
                    revision = revision.create({})
                if not revision.checked_at or revision.checked_at <= now - timedelta(
                    minutes=5
                ):
                    index = self.env["oducustomer.data.index"].sudo()
                    if (
                        revision.fingerprint != data
                        or not revision.counted_at
                        or revision.counted_at <= now - timedelta(hours=6)
                    ):
                        index._refresh(now)
                        revision.write(dict(fingerprint=data, counted_at=now))
                    else:
                        index._refresh_recent(now)
                    revision.checked_at = now
            return True
        self.env.cr.execute(
            """SELECT id,kind FROM oducustomer_segment WHERE observed_at IS NULL OR (
                   observed_at<=%s AND (observed_at<=%s
                   OR audience_revision IS DISTINCT FROM CASE WHEN kind='manual' THEN %s ELSE %s END
                   OR (kind='domain' AND smart_rules IS NOT NULL)))
                ORDER BY observed_at NULLS FIRST,id LIMIT 8 FOR UPDATE SKIP LOCKED""",
            [now - timedelta(minutes=5), now - timedelta(hours=6), manual, dynamic],
        )
        rows = self.env.cr.fetchall()
        until = monotonic() + 0.3
        for segment_id, kind in rows:
            self.env["oducustomer.segment"].sudo().browse(segment_id)._observe_members(
                now,
                manual if kind == "manual" else dynamic,
            )
            if monotonic() >= until:
                return True
        return len(rows) == 8

from odoo import SUPERUSER_ID, fields, models
from odoo.exceptions import AccessError, ValidationError


COLUMNS = [
    ("name", "Item name"),
    ("category", "Category"),
    ("description", "Description"),
    ("url", "URL"),
]


class Collection(models.Model):
    _name = "oducustomer.collection"
    _description = "Marketing collection"
    _order = "name, id"

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True, index=True
    )
    active = fields.Boolean(default=True)
    item_ids = fields.One2many(
        "oducustomer.collection.item", "collection_id", string="Items", copy=True
    )


class CollectionItem(models.Model):
    _name = "oducustomer.collection.item"
    _description = "Marketing collection item"
    _order = "sequence, id"

    collection_id = fields.Many2one(
        "oducustomer.collection", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    category = fields.Char()
    description = fields.Text()
    url = fields.Char(string="URL")
    _category_order = models.Index("(collection_id, category, sequence, id)")
    _item_order = models.Index("(collection_id, sequence, id)")


class Step(models.Model):
    _inherit = "oducustomer.step"

    collection_id = fields.Many2one(
        "oducustomer.collection", string="Collection", ondelete="restrict"
    )
    collection_filter = fields.Selection(
        [
            ("all", "All items"),
            ("fixed", "Fixed category"),
            ("profile", "Category from contact attribute"),
            ("entry", "Category from trigger event"),
        ],
        string="Filter items",
        required=True,
        default="all",
    )
    collection_match = fields.Char(string="Category or attribute key")
    collection_column = fields.Selection(
        COLUMNS, required=True, default="name", string="Field to save"
    )

    def _query_config(self):
        if self.kind != "collection":
            return super()._query_config()
        collection = self.collection_id
        if (
            not collection
            or not collection.active
            or collection.company_id != self.env.company
        ):
            raise ValidationError(
                self.env._("Choose an active collection in the current company.")
            )
        collection.check_access("read")
        key = (self.query_key or "").strip()
        match = (self.collection_match or "").strip()
        if not key or (self.collection_filter != "all" and not match):
            raise ValidationError(
                self.env._(
                    "Enter the destination attribute and the selected lookup value or key."
                )
            )
        if self.query_mode == "rows" and not 1 <= self.query_limit <= 50:
            raise ValidationError(self.env._("Choose a record limit between 1 and 50."))
        if self.env.uid == SUPERUSER_ID:
            raise ValidationError(
                self.env._(
                    "Use a named internal user to publish or preview an object query."
                )
            )
        config = dict(
            source="collection",
            collection=collection.id,
            company=self.env.company.id,
            user=self.env.uid,
            filter_source=self.collection_filter,
            match=match,
            mode=self.query_mode,
            key=key,
            fields=[self.collection_column]
            if self.query_mode == "first"
            else [name for name, _ in COLUMNS],
            limit=1 if self.query_mode == "first" else self.query_limit,
        )
        self._query_records(config)
        return config

    def _query_attributes(self, config, rows, value):
        attributes = super()._query_attributes(config, rows, value)
        if config["source"] == "collection" and config["mode"] == "rows":
            attributes[f"{config['key']}_names"] = ", ".join(
                row["name"] for row in rows
            )
        return attributes

    def _query_result(self, config, profile, entry_event=None):
        if config["source"] != "collection":
            return super()._query_result(config, profile, entry_event)
        records = self._query_records(config)
        collection = (
            records.env["oducustomer.collection"].browse(config["collection"]).exists()
        )
        if not collection:
            raise AccessError(self.env._("Collection unavailable."))
        collection.check_access("read")
        if collection.company_id.id != config["company"]:
            raise AccessError(self.env._("Collection unavailable."))
        domain = [
            ("collection_id", "=", collection.id),
            ("collection_id.active", "=", True),
        ]
        source, category = config["filter_source"], config["match"]
        if source in ("profile", "entry"):
            data = (
                profile.attributes
                if source == "profile"
                else (
                    entry_event.payload
                    if entry_event and entry_event.profile_id == profile
                    else None
                )
            )
            category = data.get(category) if isinstance(data, dict) else None
        if source != "all":
            if not isinstance(category, str) or not category.strip():
                return [], [] if config["mode"] == "rows" else None
            domain.append(("category", "=", category.strip()))
        items = records.search(domain, order="sequence, id", limit=config["limit"])
        rows = [
            {field: item[field] or None for field in config["fields"]} for item in items
        ]
        if config["mode"] == "rows":
            return rows, rows
        return rows, rows[0][config["fields"][0]] if rows else None

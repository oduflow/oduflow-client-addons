import csv
import io
from collections import defaultdict

from odoo import Command, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL


class BroadcastCSV(models.TransientModel):
    _name = "oducustomer.broadcast.csv"
    _description = "Broadcast CSV recipients"

    broadcast_id = fields.Many2one(
        "oducustomer.broadcast", required=True, readonly=True
    )
    file_data = fields.Binary(string="CSV file", required=True, attachment=False)
    filename = fields.Char()
    reviewed = fields.Boolean(readonly=True)
    profile_ids = fields.Many2many("oducustomer.profile", readonly=True)
    matched = fields.Integer(string="Matched contacts", readonly=True)
    eligible = fields.Integer(
        string="Currently subscribed for this send", readonly=True
    )
    repeated = fields.Integer(string="Repeated rows", readonly=True)
    missing = fields.Integer(string="Unknown values", readonly=True)
    ambiguous = fields.Integer(string="Ambiguous values", readonly=True)
    details = fields.Text(string="Preview (first 100 rows)", readonly=True)

    def write(self, vals):
        if "file_data" in vals or "broadcast_id" in vals:
            vals = {**vals, "reviewed": False}
        return super().write(vals)

    def _values_from_file(self):
        try:
            content = self.file_data.content.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ValidationError(self.env._("Upload a UTF-8 CSV file.")) from exc
        first = content.split("\n", 1)[0]
        try:
            delimiter = csv.Sniffer().sniff(first, delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
        rows = csv.reader(
            io.StringIO(content, newline=""),
            delimiter=delimiter,
            strict=True,
        )
        try:
            headers = [cell.strip().lower() for cell in next(rows, [])]
            columns = [
                i
                for i, cell in enumerate(headers)
                if cell in ("id", "external_id", "email")
            ]
            if len(columns) != 1:
                raise ValidationError(
                    self.env._(
                        "Include exactly one identifier column: email, external_id or id."
                    )
                )
            index = columns[0]
            values = []
            for row in rows:
                if not any(cell.strip() for cell in row):
                    continue
                if (
                    len(row) != len(headers)
                    or not row[index].strip()
                    or "\x00" in row[index]
                ):
                    raise ValidationError(
                        self.env._(
                            "Invalid identifier or column count on CSV line %s.",
                            rows.line_num,
                        )
                    )
                values.append(row[index].strip())
        except csv.Error as exc:
            raise ValidationError(
                self.env._("Invalid CSV near line %s.", rows.line_num)
            ) from exc
        if not values:
            raise ValidationError(self.env._("The CSV contains no recipients."))
        return headers[index] == "email", values

    def _open(self):
        return dict(
            type="ir.actions.act_window",
            res_model=self._name,
            res_id=self.id,
            name=self.env._("Select CSV recipients"),
            views=[(False, "form")],
            target="new",
        )

    def action_preview(self):
        self.ensure_one()
        self.check_access("write")
        email, values = self._values_from_file()
        keys = [v.lower() for v in values] if email else values
        profiles = self.env["oducustomer.profile"]
        profiles.flush_model(["email", "external_id", "name"])
        column = SQL("lower(btrim(email))") if email else SQL("external_id")
        matches = defaultdict(list)
        for key, pid, name in self.env.execute_query(
            SQL(
                "SELECT %s,id,name FROM oducustomer_profile WHERE %s=ANY(%s) AND id IN (%s)",
                column,
                column,
                list(set(keys)),
                profiles._search([]).select(),
            )
        ):
            matches[key].append((pid, name))
        selected = []
        seen = set()
        details = []
        repeated = missing = ambiguous = 0
        for key, value in zip(keys, values):
            if key in seen:
                repeated += 1
                result = self.env._("Repeated")
            elif not matches[key]:
                missing += 1
                result = self.env._("Unknown")
            elif len(matches[key]) > 1:
                ambiguous += 1
                result = self.env._("Ambiguous")
            else:
                pid, result = matches[key][0]
                selected.append(pid)
            seen.add(key)
            if len(details) < 100:
                details.append(f"{value} → {result}")
        domain = [("id", "in", selected), ("subscribed", "=", True)]
        if topic := self.broadcast_id.topic_id:
            domain.append(("topic_ids", "in", topic.ids))
        self.write(
            dict(
                reviewed=True,
                profile_ids=[Command.set(selected)],
                matched=len(selected),
                eligible=profiles.search_count(domain),
                repeated=repeated,
                missing=missing,
                ambiguous=ambiguous,
                details="\n".join(details),
            )
        )
        return self._open()

    def action_apply(self):
        self.ensure_one()
        self.check_access("write")
        broadcast = self.broadcast_id
        broadcast._lock()
        if broadcast.state != "draft" or not self.reviewed or not self.profile_ids:
            raise UserError(
                self.env._("Preview matching contacts for a draft broadcast first.")
            )
        segment = self.env["oducustomer.segment"].create(
            dict(
                name=self.env._("%s · CSV", broadcast.name),
                kind="manual",
                profile_ids=[Command.set(self.profile_ids.ids)],
            )
        )
        broadcast.segment_id = segment
        self.unlink()
        return dict(type="ir.actions.act_window_close")

"""Reviewed profile imports and scoped exports. CSV columns are never ORM field paths."""

import csv
import hashlib
import io
import json
import math
import re
from collections import Counter, defaultdict

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL, email_normalize
from odoo.tools.binary import BinaryBytes


MAX_ROWS = 1000
MAX_COLUMNS = 32
MAX_EXPORT = 10000
IDENTITY = {"external_id", "name", "email"}
MAPPED = {"text", "json"}
PRIVATE = re.compile(
    r"token|password|passwd|passphrase|secret|credential|session|authorization|bearer|"
    r"(api|private|access)[_-]?key|consent|subscri|opt[_-]?(in|out)",
    re.I,
)


def _safe_cell(value):
    """Keep spreadsheet software from treating untrusted text as a formula."""
    if re.fullmatch(r"-[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value):
        return value
    if value.startswith(("\r", "\n", "\t")) or value.lstrip().startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ):
        return "'" + value
    return value


def _csv_file(rows):
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="utf-8-sig", newline="", write_through=True)
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    for row in rows:
        writer.writerow([_safe_cell(str(cell)) for cell in row])
        if buffer.tell() > 10 * 1024 * 1024:
            raise OverflowError
    return BinaryBytes(buffer.getvalue())


def _scalar(value):
    if isinstance(value, str):
        return len(value) <= 4096 and "\x00" not in value and not re.search(r"[\ud800-\udfff]", value)
    if type(value) is int:
        return abs(value) <= 2**53 - 1
    return value is None or isinstance(value, bool) or (isinstance(value, float) and math.isfinite(value))


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    def action_import_people_csv(self):
        return self.env["oducustomer.people.csv"].create({})._open()

    def action_export_people_csv(self):
        self.check_access("read")
        return (
            self.env["oducustomer.people.csv"]
            .create(
                {
                    "operation": "export",
                    "selection": self.ids,
                    "scope": "selected" if self else "segment",
                }
            )
            ._open()
        )


class PeopleCSV(models.TransientModel):
    _name = "oducustomer.people.csv"
    _description = "People CSV"

    operation = fields.Selection(
        [("import", "Import"), ("export", "Export")], default="import", required=True, readonly=True
    )
    state = fields.Selection(
        [
            ("upload", "Upload"),
            ("map", "Match columns"),
            ("review", "Review"),
            ("done", "Imported"),
            ("export", "Export"),
            ("ready", "Download"),
        ],
        readonly=True,
    )
    file_data = fields.Binary(string="CSV file", attachment=False)
    filename = fields.Char()
    mode = fields.Selection(
        [
            ("both", "Create and update"),
            ("create", "Create only"),
            ("update", "Update only"),
        ],
        default="both",
        required=True,
        string="Import mode",
    )
    segment_id = fields.Many2one("oducustomer.segment", string="Add to manual segment")
    column_ids = fields.One2many("oducustomer.people.csv.column", "wizard_id", string="Column mapping")
    signature = fields.Char(readonly=True)
    create_count = fields.Integer(string="New profiles", readonly=True)
    update_count = fields.Integer(string="Changed profiles", readonly=True)
    unchanged_count = fields.Integer(string="Unchanged profiles", readonly=True)
    error_count = fields.Integer(string="Rejected rows", readonly=True)
    preview = fields.Html(string="Import preview", readonly=True)
    errors = fields.Binary(string="Row errors", readonly=True, attachment=False)
    error_filename = fields.Char(readonly=True)

    scope = fields.Selection(
        [
            ("selected", "Selected profiles"),
            ("segment", "Segment members"),
            ("all", "All profiles"),
        ],
        string="Export scope",
        default="segment",
        required=True,
    )
    selection = fields.Json(readonly=True)
    selection_count = fields.Integer(string="Selected profiles", readonly=True)
    source_id = fields.Many2one("oducustomer.segment", string="From segment")
    exclude_id = fields.Many2one("oducustomer.segment", string="Exclude segment")
    subscribed_only = fields.Boolean(string="Only subscribed profiles")
    attribute_keys = fields.Char(string="Attribute keys")
    export_count = fields.Integer(string="Exported profiles", readonly=True)
    export_file = fields.Binary(
        string="People CSV file", readonly=True, attachment=False, groups="base.group_allow_export"
    )
    export_filename = fields.Char(readonly=True)

    @api.model
    def _require_export(self):
        if not self.env.user.has_group("base.group_allow_export"):
            raise AccessError(self.env._("Odoo export permission is required."))

    @api.model_create_multi
    def create(self, vals_list):
        clean = []
        for vals in vals_list:
            if vals.get("operation") == "export":
                self._require_export()
                selected = vals.get("selection") or []
                if (
                    not isinstance(selected, list)
                    or len(selected) > MAX_EXPORT
                    or not all(type(i) is int and 0 < i < 2**31 for i in selected)
                ):
                    raise ValidationError(self.env._("Select at most 10,000 profiles."))
                clean.append(
                    dict(
                        operation="export",
                        state="export",
                        selection=selected,
                        selection_count=len(selected),
                        scope=vals.get("scope", "segment"),
                    )
                )
            else:
                clean.append(
                    dict(
                        operation="import",
                        state="upload",
                        file_data=vals.get("file_data"),
                        filename=vals.get("filename"),
                        mode=vals.get("mode", "both"),
                        segment_id=vals.get("segment_id"),
                    )
                )
        # Ignore default_* supplied via RPC, including defaults for the review and export files.
        return super(PeopleCSV, self.with_context({})).create(clean).with_env(self.env)

    def write(self, vals):
        self.ensure_one()
        allowed = {
            "upload": {"file_data", "filename", "mode", "segment_id"},
            "map": {"column_ids", "mode", "segment_id"},
            "export": {"source_id", "exclude_id", "scope", "subscribed_only", "attribute_keys"},
        }
        if vals.keys() - allowed.get(self.state, set()):
            raise UserError(self.env._("Return to the matching step before editing the import."))
        if "column_ids" in vals and any(
            cmd[0] != Command.UPDATE or cmd[1] not in self.column_ids.ids for cmd in vals["column_ids"]
        ):
            raise ValidationError(self.env._("Edit only the columns in this file."))
        return super().write(vals)

    def _step(self, state):
        self.ensure_one()
        self.check_access("write")
        self.flush_recordset()
        self.env.execute_query(SQL("SELECT id FROM oducustomer_people_csv WHERE id=%s FOR UPDATE", self.id))
        self.invalidate_recordset()
        if self.state != state:
            raise UserError(self.env._("This CSV step has already changed. Reopen the wizard."))

    def _open(self):
        return dict(
            type="ir.actions.act_window",
            res_model=self._name,
            res_id=self.id,
            name=self.env._("Import people from CSV")
            if self.operation == "import"
            else self.env._("Export people to CSV"),
            views=[(False, "form")],
            target="new",
            context={"dialog_size": "extra-large"},
        )

    def _rows(self):
        if not self.file_data or self.file_data.size > 2 * 1024 * 1024:
            raise ValidationError(self.env._("Choose a CSV file up to 2 MiB."))
        try:
            content = self.file_data.content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValidationError(self.env._("Upload a UTF-8 CSV file.")) from exc
        if "\x00" in content:
            raise ValidationError(self.env._("The CSV contains a null character."))
        try:
            delimiter = csv.Sniffer().sniff(content.partition("\n")[0], delimiters=",;\t").delimiter
        except csv.Error:
            delimiter = ","
        reader = csv.reader(io.StringIO(content, newline=""), delimiter=delimiter, strict=True)
        try:
            headers = [cell.strip() for cell in next(reader, [])]
            if (
                not 1 <= len(headers) <= MAX_COLUMNS
                or len(set(h.casefold() for h in headers)) != len(headers)
                or any(not h or len(h) > 100 or not h.isprintable() for h in headers)
            ):
                raise ValidationError(self.env._("Use 1–32 unique column names of up to 100 characters."))
            rows = []
            for cells in reader:
                if any(c.strip() for c in cells):
                    rows.append((reader.line_num, [v.strip() for v in cells]))
                    if len(rows) > MAX_ROWS:
                        raise ValidationError(self.env._("Import at most 1,000 data rows at a time."))
        except csv.Error as exc:
            raise ValidationError(self.env._("Invalid CSV near line %s.", reader.line_num)) from exc
        if not rows:
            raise ValidationError(self.env._("The CSV contains no profiles."))
        return headers, rows

    def _safe_key(self, key):
        return (
            re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", key)
            and key.lower() not in self.env["oducustomer.profile"]._fields
            and not PRIVATE.search(key)
        )

    def _profiles(self):
        # Keep the caller's company scope while dropping default_subscribed, default_topic_ids, etc.
        return self.env["oducustomer.profile"].with_context(
            {},
            allowed_company_ids=self.env.companies.ids,
            lang=self.env.lang,
        )

    def action_match(self):
        self._step("upload")
        headers, rows = self._rows()
        columns = []
        for index, header in enumerate(headers):
            name = header.lower()
            target = name if name in IDENTITY else "ignore"
            prefix, _, key = header.partition(".")
            if prefix in ("attribute", "json") and self._safe_key(key):
                target = "json" if prefix == "json" else "text"
            sample = next((cells[index] for _, cells in rows if len(cells) == len(headers) and cells[index]), "")
            columns.append(
                dict(
                    wizard_id=self.id,
                    position=index,
                    heading=header,
                    sample=sample[:80],
                    target=target,
                    attribute_key=key if target in MAPPED else (header if self._safe_key(header) else False),
                )
            )
        self.env["oducustomer.people.csv.column"].with_context({}).create(columns)
        super().write({"state": "map"})
        return self._open()

    def _mapping(self, headers):
        columns = self.column_ids.sorted("position")
        if [(c.position, c.heading) for c in columns] != list(enumerate(headers)):
            raise ValidationError(self.env._("The column mapping does not match the file."))
        targets = set()
        mapping = []
        for column in columns:
            target = column.target
            key = (column.attribute_key or "").strip() if target in MAPPED else target
            if target != "ignore":
                if target in MAPPED and not self._safe_key(key):
                    raise ValidationError(
                        self.env._(
                            "Use a non-sensitive attribute key starting with a letter, up to 64 ASCII letters, digits, hyphens or underscores."
                        )
                    )
                if key in targets:
                    raise ValidationError(self.env._("Map each destination only once."))
                targets.add(key)
            mapping.append((target, key))
        if "external_id" not in targets:
            raise ValidationError(self.env._("Map one column to External ID."))
        if self.mode != "update" and not {"name", "email"} <= targets:
            raise ValidationError(self.env._("Map Name and Email to create profiles."))
        return mapping

    def _values(self, cells, mapping):
        patch = {}
        for (target, key), cell in zip(mapping, cells):
            if target not in MAPPED or not cell:
                continue
            try:
                value = json.loads(cell) if target == "json" else cell
            except (ValueError, RecursionError):
                raise ValidationError(self.env._("Invalid JSON in attribute %s.", key)) from None
            if not _scalar(value):
                raise ValidationError(
                    self.env._("Attribute %s must be a short text, number, boolean or null.", key)
                )
            patch[key] = value
        return patch

    def _plan(self):
        headers, rows = self._rows()
        mapping = self._mapping(headers)
        segment = self.segment_id
        if segment:
            segment.check_access("write")
            if segment.kind != "manual":
                raise ValidationError(self.env._("Choose a manual segment."))
        profiles = self._profiles()
        keys = Counter()
        addresses = Counter()
        data = []
        for line, cells in rows:
            values = {t: v for (t, _), v in zip(mapping, cells) if t in IDENTITY}
            key = values.get("external_id", "")
            email = values.get("email", "")
            keys[key] += 1
            if email:
                addresses[email.lower()] += 1
            data.append((line, cells, key, email, values.get("name", "")))
        existing = profiles.search([("external_id", "in", list(keys))])
        matches = {person.external_id: person for person in existing}
        members = (
            set(profiles.search([("id", "in", existing.ids), ("segment_ids", "in", segment.ids)]).ids)
            if segment
            else set()
        )
        owners = defaultdict(set)
        if addresses:
            profiles.flush_model(["email"])
            for email, pid in self.env.execute_query(
                SQL(
                    "SELECT lower(btrim(email)), id FROM oducustomer_profile "
                    "WHERE lower(btrim(email))=ANY(%s) AND id IN (%s)",
                    list(addresses),
                    profiles._search([]).select(),
                )
            ):
                owners[email].add(pid)

        plan = []
        for line, cells, key, email, name in data:
            person = matches.get(key)
            item = dict(line=line, key=key, email=email, name=name, status="error")
            plan.append(item)
            if len(cells) != len(mapping):
                item["error"] = self.env._("Wrong number of columns.")
            elif not key or len(key) > 200 or not key.isprintable():
                item["error"] = self.env._("Missing or invalid external ID.")
            elif keys[key] > 1:
                item["error"] = self.env._("Repeated external ID in file.")
            elif email and addresses[email.lower()] > 1:
                item["error"] = self.env._("Repeated email in file.")
            elif email and (
                len(email) > 254
                or not email.isprintable()
                or (email_normalize(email) or "").lower() != email.lower()
            ):
                item["error"] = self.env._("Enter a single email address.")
            elif email and owners[email.lower()] - ({person.id} if person else set()):
                item["error"] = self.env._("Email belongs to another profile.")
            elif person and email and person.email.strip().lower() != email.lower():
                item["error"] = self.env._("The email differs from the existing profile.")
            elif person and self.mode == "create":
                item["error"] = self.env._("Profile already exists.")
            elif not person and self.mode == "update":
                item["error"] = self.env._("Unknown external ID.")
            elif not person and not (name and email):
                item["error"] = self.env._("New profiles need a name and email.")
            elif name and (not name.isprintable() or len(name) > 255):
                item["error"] = self.env._("Invalid profile name.")
            else:
                try:
                    patch = self._values(cells, mapping)
                except ValidationError as exc:
                    item["error"] = str(exc)
                    continue
                if (
                    person
                    and patch
                    and person.attributes is not False
                    and person.attributes is not None
                    and not isinstance(person.attributes, dict)
                ):
                    item["error"] = self.env._("The stored attributes must be a JSON object.")
                    continue
                if not person:
                    item.update(
                        status="create",
                        changes=dict(external_id=key, name=name, email=email, attributes=patch, subscribed=False),
                    )
                    continue
                changes = {}
                if name and person.name != name:
                    changes["name"] = name
                if patch:
                    before = person.attributes or {}
                    after = {**before, **patch}
                    if json.dumps(before, sort_keys=True) != json.dumps(after, sort_keys=True):
                        changes["attributes"] = after
                add = bool(segment and person.id not in members)
                if changes or add:
                    person.check_access("write")
                item.update(
                    status="update" if changes or add else "unchanged",
                    pid=person.id,
                    add=add,
                    changes=changes,
                    before=(person.name, person.email, person.attributes, person.subscribed),
                )
        fingerprint = hashlib.sha256(json.dumps([mapping, self.mode, segment.id]).encode())
        for item in plan:
            fingerprint.update(json.dumps(item, sort_keys=True).encode())
        return plan, fingerprint.hexdigest()

    def action_preview(self):
        self._step("map")
        plan, signature = self._plan()
        counts = Counter(item["status"] for item in plan)
        labels = {
            "create": self.env._("Create"),
            "update": self.env._("Update"),
            "unchanged": self.env._("Unchanged"),
        }
        errors = [(item["line"], item["key"], item["error"]) for item in plan if "error" in item]
        headings = (
            self.env._("Line"),
            self.env._("External ID"),
            self.env._("Name"),
            self.env._("Email"),
            self.env._("Result"),
        )
        header = Markup("").join(Markup("<th>%s</th>") % h for h in headings)
        preview = Markup('<table class="table table-sm"><thead><tr>%s</tr></thead><tbody>') % header
        for item in sorted(plan, key=lambda row: row["status"] != "error")[:30]:
            values = (
                item["line"],
                item["key"],
                item["name"],
                item["email"],
                item.get("error") or labels[item["status"]],
            )
            preview += Markup("<tr>%s</tr>") % Markup("").join(
                Markup("<td>%s</td>") % str(v)[:200] for v in values
            )
        error_file = _csv_file([("line", "external_id", "error"), *errors]) if errors else False
        super().write(
            dict(
                state="review",
                signature=signature,
                preview=preview + Markup("</tbody></table>"),
                create_count=counts["create"],
                update_count=counts["update"],
                unchanged_count=counts["unchanged"],
                error_count=counts["error"],
                errors=error_file,
                error_filename="people-errors.csv",
            )
        )
        return self._open()

    def action_back(self):
        self._step("review")
        super().write(dict(state="map", signature=False, preview=False, errors=False))
        return self._open()

    def action_apply(self):
        return self._apply(skip_errors=False)

    def action_apply_valid(self):
        return self._apply(skip_errors=True)

    def _apply(self, *, skip_errors):
        self._step("review")
        plan, signature = self._plan()
        if signature != self.signature:
            raise UserError(self.env._("Profiles or mappings changed. Go back and preview again."))
        if not any(item["status"] in ("create", "update") for item in plan):
            raise UserError(self.env._("There are no changes to apply."))
        if self.error_count and not skip_errors:
            raise UserError(self.env._("Choose Import valid rows to skip rejected rows."))
        profiles = self._profiles()
        new = [item["changes"] for item in plan if item["status"] == "create"]
        linked = profiles.create(new).ids if new else []
        for item in plan:
            if item["status"] != "update":
                continue
            if item["changes"]:
                profiles.browse(item["pid"]).write(item["changes"])
            if item["add"]:
                linked.append(item["pid"])
        if self.segment_id and linked:
            self.segment_id.with_env(profiles.env).write({"profile_ids": [Command.link(pid) for pid in linked]})
        super().write(dict(state="done", file_data=False, signature=False, preview=False))
        self.column_ids.unlink()
        return self._open()

    def action_export(self):
        self._require_export()
        self._step("export")
        domain = fields.Domain.TRUE
        if self.scope == "selected":
            if not self.selection:
                raise ValidationError(self.env._("Select profiles in People before exporting."))
            domain &= fields.Domain("id", "in", self.selection)
        elif self.scope == "segment":
            if not self.source_id:
                raise ValidationError(self.env._("Choose a segment to export."))
            self.source_id.check_access("read")
            domain &= self.source_id._membership_domain()
        if self.exclude_id:
            self.exclude_id.check_access("read")
            domain &= ~self.exclude_id._membership_domain()
        if self.subscribed_only:
            domain &= fields.Domain("subscribed", "=", True)
        keys = [key.strip() for key in (self.attribute_keys or "").split(",") if key.strip()]
        if len(set(keys)) != len(keys) or len(keys) > MAX_COLUMNS - 4 or any(not self._safe_key(k) for k in keys):
            raise ValidationError(self.env._("Choose up to 28 distinct, non-sensitive attribute keys."))
        profiles = self.env["oducustomer.profile"].search(domain, order="id", limit=MAX_EXPORT + 1)
        if not profiles:
            raise ValidationError(self.env._("No profiles match this export."))
        if len(profiles) > MAX_EXPORT:
            raise ValidationError(self.env._("Narrow the export to at most 10,000 profiles."))

        def rows():
            yield ["external_id", "name", "email", "subscribed", *("json." + key for key in keys)]
            for person in profiles:
                attributes = person.attributes if keys and isinstance(person.attributes, dict) else {}
                values = []
                for key in keys:
                    if key in attributes and not _scalar(attributes[key]):
                        raise ValidationError(
                            self.env._("Attribute %s must be a short text, number, boolean or null.", key)
                        )
                    values.append(json.dumps(attributes[key], ensure_ascii=False) if key in attributes else "")
                yield [person.external_id, person.name, person.email, str(person.subscribed).lower(), *values]

        try:
            output = _csv_file(rows())
        except OverflowError as exc:
            raise ValidationError(self.env._("Reduce the number of profiles or attributes to export.")) from exc
        super().write(
            dict(state="ready", export_file=output, export_filename="people.csv", export_count=len(profiles))
        )
        return self._open()


class PeopleCSVColumn(models.TransientModel):
    _name = "oducustomer.people.csv.column"
    _description = "People CSV column"
    _order = "position"

    wizard_id = fields.Many2one("oducustomer.people.csv", required=True, ondelete="cascade")
    position = fields.Integer(readonly=True, required=True)
    heading = fields.Char(string="CSV heading", readonly=True, required=True)
    sample = fields.Char(string="Example", readonly=True)
    target = fields.Selection(
        [
            ("ignore", "Ignore"),
            ("external_id", "External ID"),
            ("name", "Name"),
            ("email", "Email"),
            ("text", "Text attribute"),
            ("json", "JSON attribute"),
        ],
        required=True,
        default="ignore",
        string="Import as",
    )
    attribute_key = fields.Char(string="Attribute key")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            wizard = self.env["oducustomer.people.csv"].browse(vals["wizard_id"])
            wizard.check_access("write")
            if wizard.state != "upload":
                raise UserError(self.env._("Edit only the columns in this file."))
        return super().create(vals_list)

    def write(self, vals):
        if vals.keys() - {"target", "attribute_key"} or any(row.wizard_id.state != "map" for row in self):
            raise UserError(self.env._("Edit only the columns in this file."))
        return super().write(vals)

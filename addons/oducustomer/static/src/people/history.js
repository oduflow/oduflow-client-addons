import { Component, proxy, t, useEffect, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { deserializeDateTime, formatDateTime, serializeDateTime } from "@web/core/l10n/dates";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

const { DateTime } = luxon;
const panels = {
    activity: { model: "oducustomer.profile.activity", time: "occurred_at", kind: "kind",
        columns: [_t("Activity type"), _t("Activity name"), _t("Timestamp")],
        fields: ["kind", "name", "occurred_at", "event_id", "delivery_id", "journey_id", "campaign_id", "next_entry_at", "skipped_interval_days"],
        types: { event: _t("Event"), attribute: _t("Attributes"), consent: _t("Consent"), message: _t("Email created"),
            accepted: _t("SMTP accepted"), failed: _t("Email failed"), unknown: _t("Delivery unconfirmed"),
            skipped: _t("Email skipped"), open: _t("Email opened"), click: _t("Link clicked"), journey: _t("Journey entered"), reentry_skipped: _t("Repeat entry skipped"), step: _t("Workflow step") } },
    sent: { model: "oducustomer.delivery", time: "create_date", kind: "state",
        columns: [_t("Subject"), _t("Campaign"), _t("Recipient"), _t("Status"), _t("Date created")],
        fields: ["subject", "campaign_id", "recipient_email", "state", "create_date"],
        types: { accepted: _t("SMTP accepted"), failed: _t("Failed"), unknown: _t("Unconfirmed") } },
    journeys: { model: "oducustomer.journey", time: "create_date", kind: "state",
        columns: [_t("Campaign"), _t("Status"), _t("Entered"), _t("Signup source at entry"), _t("Path")],
        fields: ["campaign_id", "state", "create_date", "signup_entry"],
        types: { waiting: _t("Waiting"), sending: _t("Sending"), review: _t("Needs review"), done: _t("Completed"),
            batch: _t("Processing batch"), exit: _t("Exited"), draft: _t("Awaiting email approval") } },
    changes: { model: "oducustomer.attribute.change", time: "create_date",
        columns: [_t("Attribute"), _t("Old value"), _t("New value"), _t("Changed by"), _t("Timestamp")],
        fields: ["name", "value_changes", "create_uid", "workflow_campaign_id", "workflow_source", "create_date"] },
};

class PeopleHistory extends Component {
    static template = "oducustomer.PeopleHistory";
    props = useProps({ ...standardWidgetProps, section: t.string(), compact: t.boolean() });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ rows: [], offset: 0, filter: "", from: "", to: "", more: false, loading: true, failed: false, retry: 0 });
        useEffect(() => {
            const id = this.props.record.resId;
            const section = this.props.section;
            const { offset, filter, from, to } = this.state;
            // Re-read after the attribute editor saves and the form reloads.
            this.props.record.data.attributes;
            this.state.retry;
            let current = true;
            const fetch = async () => {
                if (!id) { this.state.rows = []; this.state.loading = false; return; }
                this.state.loading = true;
                this.state.failed = false;
                try {
                    const rows = await this.load(id, section, offset, filter, from, to);
                    if (current) {
                        this.state.rows = rows.slice(0, this.limit);
                        this.state.more = rows.length > this.limit;
                    }
                } catch {
                    if (current) { this.state.failed = true; this.state.more = false; }
                } finally {
                    if (current) { this.state.loading = false; }
                }
            };
            fetch();
            return () => { current = false; };
        });
    }

    get limit() { return this.props.compact ? 4 : 20; }
    get panel() { return panels[this.props.section]; }

    get columns() {
        const columns = this.panel.columns;
        return this.props.compact && this.props.section === "sent" ? columns.filter((_, i) => i !== 2) : columns;
    }

    async load(id, section, offset, filter, from, to) {
        if (section === "segments") {
            return this.orm.call("oducustomer.profile", "matching_segments", [[id]], {offset, limit: this.limit + 1});
        }
        const panel = this.panel;
        const domain = [["profile_id", "=", id]];
        if (section === "sent") { domain.push(["state", "in", Object.keys(panel.types)]); }
        if (filter) { domain.push([panel.kind, "=", filter]); }
        if (from) { domain.push([panel.time, ">=", serializeDateTime(DateTime.fromISO(from).startOf("day"))]); }
        if (to) { domain.push([panel.time, "<", serializeDateTime(DateTime.fromISO(to).plus({ days: 1 }).startOf("day"))]); }
        return this.orm.searchRead(panel.model, domain, panel.fields, {
            offset, limit: this.limit + 1, order: panel.time + " desc nulls last, id desc",
        });
    }

    date(value) { return value ? formatDateTime(deserializeDateTime(value)) : "—"; }
    filter(key, value) { this.state.offset = 0; this.state[key] = value; }

    openCampaign(id) {
        return this.action.doAction({ type: "ir.actions.act_window", res_model: "oducustomer.campaign",
            res_id: id, views: [[false, "form"]], target: "current" });
    }

    async open(row) {
        const section = this.props.section;
        if (section === "journeys" || (section === "activity" && !row.event_id && !row.delivery_id && row.journey_id)) {
            const id = section === "journeys" ? row.id : row.journey_id[0];
            return this.action.doAction(await this.orm.call("oducustomer.journey", "action_path", [[id]]));
        }
        const [model, id] = section === "sent" ? ["oducustomer.delivery", row.id]
            : section === "segments" ? ["oducustomer.segment", row.id]
            : row.event_id ? ["oducustomer.event", row.event_id[0]] : ["oducustomer.delivery", row.delivery_id[0]];
        return this.action.doAction({ type: "ir.actions.act_window", res_model: model, res_id: id,
            views: [[false, "form"]], target: "new", context: { form_view_initial_mode: "readonly" } });
    }
}
registry.category("view_widgets").add("oducustomer_people_history", {
    component: PeopleHistory,
    extractProps: ({ attrs }) => ({ section: attrs.section, compact: attrs.compact === "1" }),
});

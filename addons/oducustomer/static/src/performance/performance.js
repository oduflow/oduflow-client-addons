import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { downloadFile } from "@web/core/network/download";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ControlPanel } from "@web/search/control_panel/control_panel";
import { useSetupAction } from "@web/search/action_hook";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

class EmailPerformance extends Component {
    static template = "oducustomer.EmailPerformance";
    static components = { ControlPanel };
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.actions = useService("action");
        this.state = proxy({ report: null, start: "", end: "", loading: false });
        const applied = () => ({start: this.state.report?.start, end: this.state.report?.end});
        useSetupAction({getLocalState: applied, getGlobalState: applied});
        const restored = this.props.state?.start ? this.props.state : this.props.globalState;
        onWillStart(() => this.load(restored?.start, restored?.end));
    }

    async load(start, end) {
        this.state.loading = true;
        try {
            const report = await this.orm.call("oducustomer.delivery", "performance", [], {
                start: start || null, end: end || null,
            });
            Object.assign(this.state, { report, start: report.start, end: report.end });
        } finally {
            this.state.loading = false;
        }
    }

    async apply(event) {
        event.preventDefault();
        await this.load(this.state.start, this.state.end);
    }

    async open(metric, campaignId = null) {
        const { start, end } = this.state.report;
        const action = await this.orm.call("oducustomer.delivery", "performance_deliveries", [],
            { start, end, metric, campaign_id: campaignId });
        await this.actions.doAction(action);
    }

    exportCsv() {
        const { start, end, totals, campaigns } = this.state.report;
        const rows = [[_t("Campaign ID"), _t("Campaign"), _t("Accepted"), _t("Opened"),
            _t("Clicked"), _t("Open rate"), _t("Click rate")]];
        for (const row of [...campaigns, { ...totals, name: _t("All campaigns") }]) {
            // Spreadsheet applications can interpret a campaign name as a formula.
            const name = /^\s*[=+@-]|^[\t\r\n]/.test(row.name) ? "'" + row.name : row.name;
            rows.push([row.id ?? "", name, row.accepted, row.opened, row.clicked,
                this.rate(row.opened, row.accepted), this.rate(row.clicked, row.accepted)]);
        }
        const csv = rows.map((row) =>
            row.map((value) => '"' + String(value).replaceAll('"', '""') + '"').join(",")
        ).join("\r\n");
        downloadFile("\uFEFF" + csv + "\r\n", `email-performance-${start}-${end}.csv`,
            "text/csv;charset=utf-8");
    }

    rate(count, accepted) {
        return accepted ? (100 * count / accepted).toFixed(1) + "%" : "—";
    }
}

registry.category("actions").add("oducustomer.performance", EmailPerformance);

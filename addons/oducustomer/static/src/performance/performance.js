import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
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
        this.emailRequest = 0;
        this.actions = useService("action");
        this.dialog = useService("dialog");
        this.state = proxy({ report: null, start: "", end: "", loading: false,
            emailCampaign: 0, emailRows: null, presets: [], selected: 0, naming: false, name: "", saving: false });
        const applied = () => ({start: this.state.report?.start, end: this.state.report?.end, selected: this.state.selected});
        useSetupAction({getLocalState: applied, getGlobalState: applied});
        const restored = this.props.state?.start ? this.props.state : this.props.globalState;
        onWillStart(async () => {
            await Promise.all([this.load(restored?.start, restored?.end), this.refreshPresets()]);
            const previous = this.state.presets.find((p) => p.id === restored?.selected);
            if (previous?.start === this.state.start && previous.end === this.state.end) {
                this.state.selected = previous.id;
            }
        });
    }

    async load(start, end) {
        this.state.loading = true;
        this.emailRequest++;
        this.state.emailCampaign = 0;
        this.state.emailRows = null;
        try {
            const report = await this.orm.call("oducustomer.delivery", "performance", [], {
                start: start || null, end: end || null,
            });
            Object.assign(this.state, { report, start: report.start, end: report.end });
        } finally {
            this.state.loading = false;
        }
    }

    async compareEmails(ev) {
        const campaign = Number(ev.target.value);
        const report = this.state.report;
        const request = ++this.emailRequest;
        this.state.emailCampaign = campaign;
        this.state.emailRows = null;
        if (!campaign) {
            return;
        }
        try {
            const rows = await this.orm.call("oducustomer.delivery", "email_step_performance", [], {
                start: report.start, end: report.end, campaign_id: campaign,
            });
            if (request === this.emailRequest) {
                this.state.emailRows = rows;
            }
        } catch (error) {
            if (request === this.emailRequest) {
                this.state.emailCampaign = 0;
            }
            throw error;
        }
    }

    async apply(event) {
        event.preventDefault();
        await this.load(this.state.start, this.state.end);
        this.state.selected = 0;
        this.state.naming = false;
    }

    async refreshPresets() {
        this.state.presets = await this.orm.searchRead("oducustomer.saved.report", [],
            ["name", "start", "end"]);
    }

    async choosePreset(event) {
        const preset = this.state.presets.find((p) => p.id === Number(event.target.value));
        if (preset) {
            await this.load(preset.start, preset.end);
        }
        this.state.selected = preset?.id || 0;
        this.state.naming = false;
    }

    async savePreset(event) {
        event.preventDefault();
        if (this.state.saving) {
            return;
        }
        this.state.saving = true;
        try {
            const { start, end } = this.state.report;
            const [id] = await this.orm.create("oducustomer.saved.report",
                [{ name: this.state.name.trim(), start, end }]);
            await this.refreshPresets();
            Object.assign(this.state, { selected: id, naming: false, name: "" });
        } finally {
            this.state.saving = false;
        }
    }

    deletePreset() {
        const preset = this.state.presets.find((p) => p.id === this.state.selected);
        this.dialog.add(ConfirmationDialog, {
            title: _t("Delete saved report"),
            body: _t('Delete "%s" from your saved reports?', preset.name),
            confirmLabel: _t("Delete"),
            confirmClass: "btn-danger",
            confirm: async () => {
                await this.orm.unlink("oducustomer.saved.report", [preset.id]);
                this.state.selected = 0;
                await this.refreshPresets();
            },
        });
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

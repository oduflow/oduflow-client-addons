import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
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
        useSetupAction({getLocalState: () => ({
            start: this.state.report?.start, end: this.state.report?.end,
        })});
        onWillStart(() => this.load(this.props.state?.start, this.props.state?.end));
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

    rate(count, accepted) {
        return accepted ? (100 * count / accepted).toFixed(1) + "%" : "—";
    }
}

registry.category("actions").add("oducustomer.performance", EmailPerformance);

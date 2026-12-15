import { Component, proxy, useEffect, useProps, xml } from "@odoo/owl";
import { formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class TraceStatus extends Component {
    props = useProps(standardFieldProps);
    static template = xml`<span role="status" t-out="this.status"/>`;

    setup() {
        this.state = proxy({ timed: false });
        useEffect(() => {
            const end = this.props.record.data[this.props.name];
            const delay = end ? end.toMillis() - Date.now() : 0;
            this.state.timed = delay > 0;
            if (delay > 0) {
                const timer = setTimeout(() => { this.state.timed = false; }, delay);
                return () => clearTimeout(timer);
            }
        });
    }

    get status() {
        if (this.props.record.data.trace_enabled) {
            return _t("On continuously");
        }
        const end = this.props.record.data[this.props.name];
        return end && this.state.timed
            ? _t("Until %s", formatDateTime(end))
            : _t("Off");
    }
}

registry.category("fields").add("oducustomer_trace_status", {
    component: TraceStatus,
    supportedTypes: ["datetime"],
});

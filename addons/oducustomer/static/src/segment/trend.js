import { Component, useProps } from "@odoo/owl";
import { formatDateTime } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

// Plot only observations already loaded for the history page.
class SegmentTrend extends Component {
    static template = "oducustomer.SegmentTrend";
    props = useProps(standardWidgetProps);

    get points() {
        const snapshots = this.props.record.data.snapshot_ids.records.map(row => row.data)
            .sort((a, b) => a.observed_at - b.observed_at);
        const scale = 100 / Math.max(1, ...snapshots.map(row => row.members));
        return snapshots.map(row => ({
            date: formatDateTime(row.observed_at),
            total: row.members,
            subscribed: row.subscribers,
            height: Math.max(1, row.members * scale) + "%",
            fill: (row.members ? row.subscribers / row.members * 100 : 0) + "%",
        }));
    }
}

registry.category("view_widgets").add("oc_segment_trend", { component: SegmentTrend });

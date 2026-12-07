import { Component, onMounted, onWillDestroy, proxy, useProps } from "@odoo/owl";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { formatInteger } from "@web/views/fields/formatters";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

class TrackingQueue extends Component {
    static template = "oducustomer.TrackingQueue";
    props = useProps(standardWidgetProps);

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ snapshot: null, failed: false });
        let closed = false;
        let timer;
        const refresh = async () => {
            try {
                const [snapshot] = await this.orm.searchRead("oducustomer.tracking.queue", [],
                    ["reported_at", "pending_events", "stale"], { limit: 1 });
                this.state.snapshot = snapshot;
                this.state.failed = false;
            } catch {
                this.state.failed = true;
            } finally {
                if (!closed) {
                    timer = setTimeout(refresh, 10000);
                }
            }
        };
        onMounted(refresh);
        onWillDestroy(() => {
            closed = true;
            clearTimeout(timer);
        });
    }

    get count() {
        return formatInteger(this.state.snapshot.pending_events);
    }

    get timestamp() {
        return formatDateTime(deserializeDateTime(this.state.snapshot.reported_at));
    }
}

registry.category("view_widgets").add("oducustomer_tracking_queue", { component: TrackingQueue });

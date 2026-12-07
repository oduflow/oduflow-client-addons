import { Component, onMounted, onWillDestroy, proxy, useProps } from "@odoo/owl";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { formatInteger } from "@web/views/fields/formatters";
import { _t } from "@web/core/l10n/translation";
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
                    ["reported_at", "pending_events", "stale", "has_processing_metrics",
                        "oldest_age_seconds", "confirmed_per_minute"], { limit: 1 });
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

    get oldestAge() {
        const { has_processing_metrics, pending_events, oldest_age_seconds: seconds } = this.state.snapshot;
        if (!pending_events) {
            return _t("Queue empty");
        }
        if (!has_processing_metrics) {
            return _t("Unavailable");
        }
        if (seconds < 60) {
            return _t("%s s", formatInteger(seconds));
        }
        const minutes = Math.floor(seconds / 60);
        if (minutes < 60) {
            return _t("%s min %s s", formatInteger(minutes), seconds % 60);
        }
        return _t("%s h %s min", formatInteger(Math.floor(minutes / 60)), minutes % 60);
    }

    get rate() {
        return this.state.snapshot.has_processing_metrics
            ? formatInteger(this.state.snapshot.confirmed_per_minute) : _t("Unavailable");
    }

    get timestamp() {
        return formatDateTime(deserializeDateTime(this.state.snapshot.reported_at));
    }
}

registry.category("view_widgets").add("oducustomer_tracking_queue", { component: TrackingQueue });

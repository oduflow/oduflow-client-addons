import { Component, onMounted, onWillDestroy, proxy, useProps } from "@odoo/owl";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { formatInteger } from "@web/views/fields/formatters";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

class TrackingQueue extends Component {
    static template = "oducustomer.TrackingQueue";
    props = useProps(standardWidgetProps);

    setup() {
        this.orm = useService("orm");
        this.actions = useService("action");
        this.state = proxy({ snapshot: null, failed: false, canReadDeliveries: false });
        let closed = false;
        let timer;
        const refresh = async () => {
            try {
                const [snapshot] = await this.orm.searchRead("oducustomer.tracking.queue", [],
                    ["reported_at", "pending_events", "stale", "has_processing_metrics",
                        "oldest_age_seconds", "confirmed_per_minute", "ingress_metrics",
                        "retry_waiting", "retry_exhausted", "retries_reported_at"], { limit: 1 });
                this.state.snapshot = snapshot;
                this.state.canReadDeliveries = await user.checkAccessRight("oducustomer.delivery", "read");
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

    get rows() {
        const s = this.state.snapshot;
        const tracking = {
            pending: s.pending_events,
            age: s.has_processing_metrics ? s.oldest_age_seconds : null,
            confirmed: s.has_processing_metrics ? s.confirmed_per_minute : null,
        };
        return [
            { key: "tracking", label: _t("Opens and clicks"), metrics: tracking },
            { key: "events", label: _t("Incoming events"), metrics: s.ingress_metrics?.events },
            { key: "purchases", label: _t("Purchases"), detail: _t("Included in incoming events"), metrics: s.ingress_metrics?.purchases },
        ];
    }

    get retryCounters() {
        const s = this.state.snapshot;
        return [
            { bucket: "waiting", label: _t("Waiting to retry"), value: s?.retry_waiting },
            { bucket: "exhausted", label: _t("Retries exhausted (all time)"), value: s?.retry_exhausted },
        ];
    }

    async openRetryDeliveries(bucket) {
        const action = await this.orm.call("oducustomer.tracking.queue", "action_retry_deliveries",
            [[this.state.snapshot.id], bucket]);
        return this.actions.doAction(action);
    }

    number(value) {
        return value == null ? _t("Unavailable") : formatInteger(value);
    }

    oldestAge(metrics) {
        if (metrics?.pending === 0) {
            return _t("Queue empty");
        }
        const seconds = metrics?.age;
        if (seconds == null) {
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

    timestamp(value) {
        return formatDateTime(deserializeDateTime(value));
    }
}

registry.category("view_widgets").add("oducustomer_tracking_queue", { component: TrackingQueue });

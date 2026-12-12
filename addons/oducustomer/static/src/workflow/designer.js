import { Component, onMounted, onWillDestroy, onWillStart, proxy, signal, useProps } from "@odoo/owl";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatPercentage } from "@web/views/fields/formatters";
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";
import { ControlPanel } from "@web/search/control_panel/control_panel";
import { WorkflowSimulation } from "./simulator";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

const ZOOM_LEVELS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2];
const CARD = 236;
const GUTTER = 50;
const ROW = 116;
const HEIGHT = 82;

function percentage(count, total) {
    if (!total) {
        return "—";
    }
    const ratio = count / total;
    return ratio > 0 && ratio < 0.001
        ? _t("<%s", formatPercentage(0.001))
        : formatPercentage(ratio, { digits: [16, 1] });
}

function emailMetrics(node) {
    const stats = node.email_stats;
    const metrics = [["accepted", _t("SMTP accepted")], ["open", _t("Opened")], ["click", _t("Clicked")]].map(([key, name]) => {
        const disabled = key !== "accepted" && !node.email_tracking[key];
        const count = stats[key] || 0;
        let value = "—";
        if (disabled) {
            value = _t("Tracking off");
        } else if (node.waiting_count !== null) {
            value = key === "accepted" ? count : _t("%s · %s", count, percentage(count, stats.accepted));
        }
        return { key, name, value, disabled };
    });
    if (node.conversion_goal) {
        const count = stats.converted || 0;
        metrics.push({ key: "converted", name: _t("Converted"),
            value: node.waiting_count === null ? "—" : _t("%s · %s", count, percentage(count, stats.accepted)) });
    }
    for (const [key, name] of [["skipped", _t("Skipped")], ["failed", _t("Failed")], ["unknown", _t("Unconfirmed")]]) {
        if (stats[key] > 0) {
            metrics.push({ key, name, value: stats[key], outcome: true });
        }
    }
    return metrics;
}

function arrange(steps, draft) {
    const height = draft ? HEIGHT : HEIGHT + 26;
    const nodes = [...steps, { id: 0, name: _t("Finish"), kind: "finish", outputs: {} }]
        .map((step, index) => ({ ...step, index, level: 0 }));
    const byId = new Map(nodes.map((n) => [n.id, n]));
    for (const n of nodes) {
        for (const id of Object.values(n.outputs)) {
            const target = byId.get(id || 0);
            if (target && target.index > n.index) {
                target.level = Math.max(target.level, n.level + 1);
            }
        }
    }
    const finish = byId.get(0);
    for (const n of nodes) {
        const targets = Object.values(n.outputs);
        if (targets.length && targets.every(id => !id)) {
            n.level = finish.level - 1;
        }
    }
    const levels = Map.groupBy(nodes, (n) => n.level);
    for (const n of nodes) {
        n.emailMetrics = n.email_stats ? emailMetrics(n) : [];
        n.height = height + (n.exited_count > 0 ? 26 : 0) + (n.passed_counts ? 20 : 0) + (n.email_stats ? 7 + 25 * n.emailMetrics.length : 0);
        const portCount = Object.keys(n.outputs).length;
        const labelWidth = Math.max(0, ...Object.values(n.port_labels || {}).map(s => s.length * 8 + 30));
        let portWidth = Math.min(240, Math.max(112, labelWidth));
        if (n.passed_counts) {
            n.passedLabels = {};
            for (const port of Object.keys(n.outputs)) {
                const count = n.passed_counts[port] || 0;
                const label = n.waiting_count === null ? _t("— passed") : _t("%s passed · %s", count, percentage(count, n.passed_contacts));
                n.passedLabels[port] = label;
                portWidth = Math.max(portWidth, label.length * 8 + 16);
            }
        }
        n.width = Math.max(CARD, portCount * portWidth);
    }
    const rowWidth = (row) => row.reduce((total, n) => total + n.width + GUTTER, 0);
    const usesFinishLane = (n, port) => !n.outputs[port] && (
        n.locked_ports?.includes(port) || (["until", "branch", "split", "query", "collection"].includes(n.kind) && finish.level > n.level + 1)
    );
    const finishLane = nodes.some(n => Object.keys(n.outputs).some(port => usesFinishLane(n, port))) ? GUTTER : 0;
    const width = finishLane + Math.max(...Array.from(levels.values(), rowWidth));
    let top = 20;
    for (const level of [...levels.keys()].sort((a, b) => a - b)) {
        const row = levels.get(level);
        let left = (width + finishLane - rowWidth(row) + GUTTER) / 2;
        for (const n of row) {
            n.x = left;
            n.y = top;
            left += n.width + GUTTER;
        }
        top += Math.max(...row.map(n => n.height)) + ROW - HEIGHT;
    }
    for (const n of [...nodes].reverse()) {
        const targets = Object.values(n.outputs).map(id => byId.get(id || 0)).filter(Boolean);
        if (targets.length && targets.some(t => t.id) && levels.get(n.level).length === 1) {
            const center = targets.reduce((sum, t) => sum + t.x + t.width / 2, 0) / targets.length;
            n.x = Math.min(width - n.width, Math.max(finishLane, center - n.width / 2));
        }
        n.style = `left:${n.x}px;top:${n.y}px;width:${n.width}px;height:${n.height}px`;
    }
    const edges = [];
    for (const n of nodes) {
        const ports = Object.keys(n.outputs);
        for (const [i, port] of ports.entries()) {
            const id = n.outputs[port];
            const target = byId.get(id || 0);
            if (!target) {
                continue;
            }
            const x = n.x + n.width * (i + 0.5) / ports.length;
            const y = n.y + n.height;
            const tx = target.x + target.width / 2;
            const ty = target.y;
            const middle = y + (ty - y) / 2;
            if (usesFinishLane(n, port)) {
                const lane = GUTTER / 2;
                const end = ty + target.height / 2;
                edges.push({ key: n.id + port, port: n.locked_ports?.includes(port) ? "holdout" : port,
                    path: `M ${x} ${y} Q ${x} ${y + 14} ${x - 14} ${y + 14} H ${lane + 10} Q ${lane} ${y + 14} ${lane} ${y + 24} V ${end - 10} Q ${lane} ${end} ${lane + 10} ${end} H ${target.x - 4}` });
                continue;
            }
            edges.push({ key: n.id + port, port,
                path: `M ${x} ${y} C ${x} ${middle}, ${tx} ${middle}, ${tx} ${ty - 4}` });
        }
    }
    return { nodes, edges, width, height: top - 20 };
}

class WorkflowDesigner extends Component {
    static template = "oducustomer.WorkflowDesigner";
    static path = "email-workflow";
    static components = { ControlPanel };
    props = useProps(standardActionServiceProps);
    viewport = signal.ref();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.campaign = this.props.resId || this.props.action.params?.campaign_id;
        this.sim = new WorkflowSimulation(this.orm, this.campaign, this.viewport);
        this.props.updateActionState({ resId: this.campaign });
        this.state = proxy({ graph: null, linking: null, busy: false, copying: false, selected: [], zoom: 1, viewportWidth: 0 });
        onWillStart(() => this.reload());
        onMounted(() => {
            this.resize = new ResizeObserver(([entry]) => {
                this.state.viewportWidth = entry.contentRect.width;
            });
            this.resize.observe(this.viewport());
            if (this.state.graph.draft) {
                return;
            }
            const poll = async () => {
                if (!this.sim.active && document.visibilityState === "visible") {
                    try {
                        await this.reload();
                    } catch {
                        // Keep the last snapshot on screen while the server is unreachable.
                    }
                }
                if (!this.destroyed) {
                    this.timer = setTimeout(poll, this.state.graph.refreshed_at ? 60000 : 10000);
                }
            };
            this.timer = setTimeout(poll, this.state.graph.refreshed_at ? 60000 : 10000);
        });
        onWillDestroy(() => {
            this.destroyed = true;
            this.sim.close();
            this.resize?.disconnect();
            clearTimeout(this.timer);
        });
    }

    reload() {
        this.loading ??= this.loadGraph().finally(() => { this.loading = null; });
        return this.loading;
    }

    async loadGraph() {
        const data = await this.orm.call("oducustomer.campaign", "workflow_graph", [[this.campaign]]);
        if (this.destroyed) {
            return;
        }
        this.env.config.setDisplayName(data.name);
        this.state.graph = { ...data, ...arrange(data.nodes, data.draft) };
        this.state.linking = null;
    }

    get graph() {
        return this.sim.state.layout || this.state.graph;
    }

    toggleSimulation() {
        if (this.sim.active) {
            this.sim.close();
            this.state.zoom = this.originalZoom;
            return;
        }
        // Render a separate compact layout, free of live counts and editing controls.
        this.originalZoom = this.state.zoom;
        this.state.zoom = null;
        this.state.linking = null;
        const graph = this.state.graph;
        const steps = graph.nodes.filter(n => n.id).map(n => ({
            ...n, passed_counts: null, email_stats: null, exited_count: null,
            // Reserve room for translated fallback labels as well as named paths.
            port_labels: Object.fromEntries(Object.keys(n.outputs).map(port => [port, this.portName(n, port) || port])),
        }));
        this.sim.open({ ...graph, ...arrange(steps, true) });
    }

    get scale() {
        const { zoom, viewportWidth } = this.state;
        const graph = this.graph;
        return zoom ?? Math.min(1, (viewportWidth || graph.width) / graph.width);
    }

    get scaleLabel() {
        return formatPercentage(this.scale, { digits: [16, 0] });
    }

    get smallerZoom() {
        return ZOOM_LEVELS.findLast(level => level < this.scale);
    }

    get largerZoom() {
        return ZOOM_LEVELS.find(level => level > this.scale);
    }

    get summaryTime() {
        const utc = this.state.graph.refreshed_at;
        return utc ? _t("Statistics updated %s", formatDateTime(deserializeDateTime(utc))) : _t("Preparing statistics…");
    }

    openEmail(node, metric) {
        const delivery = [["campaign_id", "=", this.campaign], ["journey_id", "!=", false],
            ["step_sequence", "=", node.index + 1]];
        const name = _t("%s · %s", node.name, metric.name);
        if (metric.outcome) {
            return this.action.doAction({
                type: "ir.actions.act_window", name,
                res_model: "oducustomer.delivery",
                views: [[this.state.graph.outcome_view_id, "list"], [false, "form"]],
                domain: [...delivery, ["state", "=", metric.key]],
            });
        }
        delivery.push(["state", "=", "accepted"]);
        if (metric.key === "converted") {
            delivery.push(["conversion_ids", "any", []]);
        } else if (metric.key !== "accepted") {
            delivery.push(["tracker_ids", "any", [["kind", "=", metric.key], ["hits", ">", 0]]]);
        }
        return this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: "oducustomer.profile",
            views: [[false, "list"], [false, "form"]],
            domain: [["delivery_ids", "any", delivery]],
        });
    }

    async previewTrigger() {
        const action = await this.orm.call("oducustomer.campaign", "action_preview_object", [[this.campaign]]);
        return this.action.doAction(action);
    }

    openExited(node) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Exited contacts · %s", node.name),
            res_model: "oducustomer.exit.contact",
            context: { exit_summary: { campaign: this.campaign, step: node.index + 1, total: node.exited_count, reasons: node.exit_reasons,
                updated: this.state.graph.refreshed_at } },
            views: [[false, "list"]],
            domain: [["campaign_id", "=", this.campaign], ["step_number", "=", node.index + 1]],
        });
    }

    exitedLabel(node) {
        return _t("%s exited here", node.exited_count);
    }

    openWaiting(node) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Waiting contacts · %s", node.name),
            res_model: "oducustomer.waiting.contact",
            views: [[false, "list"]],
            domain: [["campaign_id", "=", this.campaign], ["step_number", "=", node.index + 1]],
        });
    }

    openBranch(node, port) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("%s · %s", node.name, this.portName(node, port)),
            res_model: "oducustomer.branch.contact",
            views: [[false, "list"]],
            domain: [["campaign_id", "=", this.campaign], ["step_number", "=", node.index + 1], ["branch_port", "=", port]],
        });
    }

    passedTitle(node, port) {
        if (node.waiting_count === null) {
            return this.summaryTime;
        }
        const description = node.passed_contacts
            ? _t("%s of %s distinct contacts who took a path at this step", node.passed_counts[port] || 0, node.passed_contacts)
            : _t("No contacts have taken a path at this step yet");
        return this.portName(node, port) + " · " + description;
    }

    waitingLabel(node) {
        return _t("%s waiting", node.waiting_count ?? "—");
    }

    typeName(kind) {
        return { email: _t("Email"), wait: _t("Wait"), branch: _t("Branch"), until: _t("Wait Until"), window: _t("Time Window"), split: _t("Multi-Split"), cohort: _t("Random Cohort"), experiment: _t("Path experiment"), person: _t("Create or Update Person"), batch: _t("Batch Update"), query: _t("Query Objects"), collection: _t("Query Collection"), segment_update: _t("Manual Segment Update"), send_event: _t("Send Event"), set_attributes: _t("Set Journey Attributes"), finish: _t("Finish") }[kind];
    }

    addLabel(kind) {
        return { email: _t("Add email"), wait: _t("Add wait"), branch: _t("Add branch"), until: _t("Add Wait Until"), window: _t("Add Time Window"), split: _t("Add Multi-Split"), cohort: _t("Add Random Cohort"), experiment: _t("Add experiment"), person: _t("Create or Update Person"), batch: _t("Batch Update"), query: _t("Query Objects"), collection: _t("Query Collection"), segment_update: _t("Manual Segment Update"), send_event: _t("Send Event"), set_attributes: _t("Set Journey Attributes") }[kind];
    }

    portName(node, port) {
        return node.port_labels?.[port] || { otherwise: _t("All others"), yes: _t("Yes"), no: _t("No"), matched: _t("Condition met"), timeout: _t("Timeout"), next: _t("Next") }[port];
    }

    edit(kind, node = null) {
        const graph = this.state.graph;
        this.dialog.add(FormViewDialog, {
            title: node ? node.name : this.typeName(kind),
            resModel: "oducustomer.step", viewId: graph.view_id,
            resId: node?.id || false, canExpand: false, size: "lg",
            readonly: !graph.draft, preventEdit: !graph.draft,
            context: { default_campaign_id: this.campaign, default_kind: kind,
                ...(!node && kind === "until" ? { default_wait_mode: "paths" } : {}),
                ...(!node && ["split", "cohort"].includes(kind) ? {
                    default_route_ids: [_t("Path A"), _t("Path B")].map((name, i) => [0, 0, { name, sequence: (i+1)*10, share: 50 }]),
                } : {}),
                ...(!node && kind === "experiment" ? {
                    default_route_ids: [
                        [0, 0, { name: _t("Holdout"), sequence: 10, share: 50, is_control: true }],
                        [0, 0, { name: _t("Treatment"), sequence: 20, share: 50 }],
                    ],
                } : {}),
                default_sequence: Math.max(0, ...graph.nodes.map((n) => n.sequence || 0)) + 10 },
            onRecordSaved: () => this.reload(),
            onRecordDiscarded: () => this.reload(),
        });
    }

    toggleCopy() {
        this.state.copying = !this.state.copying;
        this.state.selected = [];
        this.state.linking = null;
    }

    copySteps() {
        return this.action.doAction({
            type: "ir.actions.act_window", name: _t("Copy workflow steps"),
            res_model: "oducustomer.workflow.copy", views: [[false, "form"]], target: "new",
            context: { default_source_id: this.campaign, default_step_ids: [[6, 0, this.state.selected]] },
        });
    }

    connect(node, port) {
        this.state.linking = { node, port };
    }

    async select(node) {
        if (this.sim.active) {
            this.sim.go(this.sim.state.order[node.id]);
            return;
        }
        if (this.state.copying) {
            const ids = this.state.selected;
            this.state.selected = ids.includes(node.id) ? ids.filter((id) => id !== node.id) : [...ids, node.id];
            return;
        }
        const link = this.state.linking;
        if (!link) {
            if (node.id) {
                this.edit(node.kind, node);
            }
            return;
        }
        if (node.index <= link.node.index || this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const target = node.id || false;
            if (link.port.startsWith("route_")) {
                const routeId = Number(link.port.slice("route_".length));
                await this.orm.write("oducustomer.route", [routeId], { target_id: target });
            } else {
                const field = { matched: "yes", timeout: "no", otherwise: "no", query_found: "yes", query_empty: "no" }[link.port] || link.port;
                const values = { [field + "_id"]: target };
                if (field === "next") {
                    values.finish_here = !target;
                }
                await this.orm.write("oducustomer.step", [link.node.id], values);
            }
            await this.reload();
        } finally {
            this.state.busy = false;
        }
    }
}
registry.category("actions").add("oducustomer.workflow", WorkflowDesigner);

import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";
import { ControlPanel } from "@web/search/control_panel/control_panel";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

const CARD = 236;
const COLUMN = 286;
const ROW = 116;
const HEIGHT = 82;

function arrange(steps) {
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
    const levels = Map.groupBy(nodes, (n) => n.level);
    const width = Math.max(...Array.from(levels.values(), (row) => row.length)) * COLUMN;
    for (const [level, row] of levels) {
        row.forEach((n, i) => {
            n.x = (width - row.length * COLUMN) / 2 + i * COLUMN + (COLUMN - CARD) / 2;
            n.y = 20 + ROW * level;
            n.style = `left:${n.x}px;top:${n.y}px;width:${CARD}px;height:${HEIGHT}px`;
        });
    }
    const edges = [];
    for (const n of nodes) {
        for (const [port, id] of Object.entries(n.outputs)) {
            const target = byId.get(id || 0);
            if (!target) {
                continue;
            }
            const x = n.x + CARD * ({ yes: 0.25, matched: 0.25, no: 0.75, timeout: 0.75, next: 0.5 }[port]);
            const y = n.y + HEIGHT;
            const tx = target.x + CARD / 2;
            const ty = target.y;
            const middle = y + (ty - y) / 2;
            edges.push({ key: n.id + port, port,
                path: `M ${x} ${y} C ${x} ${middle}, ${tx} ${middle}, ${tx} ${ty - 4}` });
        }
    }
    return { nodes, edges, width, height: (Math.max(...nodes.map((n) => n.level)) + 1) * ROW };
}

class WorkflowDesigner extends Component {
    static template = "oducustomer.WorkflowDesigner";
    static path = "email-workflow";
    static components = { ControlPanel };
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.campaign = this.props.resId || this.props.action.params?.campaign_id;
        this.props.updateActionState({ resId: this.campaign });
        this.state = proxy({ graph: null, linking: null, busy: false });
        onWillStart(() => this.reload());
    }

    async reload() {
        const data = await this.orm.call("oducustomer.campaign", "workflow_graph", [[this.campaign]]);
        this.env.config.setDisplayName(data.name);
        this.state.graph = { ...data, ...arrange(data.nodes) };
        this.state.linking = null;
    }

    typeName(kind) {
        return { email: _t("Email"), wait: _t("Wait"), branch: _t("Branch"), until: _t("Wait Until"), window: _t("Time Window"), finish: _t("Finish") }[kind];
    }

    addLabel(kind) {
        return { email: _t("Add email"), wait: _t("Add wait"), branch: _t("Add branch"), until: _t("Add Wait Until"), window: _t("Add Time Window") }[kind];
    }

    portName(port) {
        return { yes: _t("Yes"), no: _t("No"), matched: _t("Condition met"), timeout: _t("Timeout"), next: _t("Next") }[port];
    }

    edit(kind, node = null) {
        const graph = this.state.graph;
        this.dialog.add(FormViewDialog, {
            title: node ? node.name : this.typeName(kind),
            resModel: "oducustomer.step", viewId: graph.view_id,
            resId: node?.id || false, canExpand: false, size: "lg",
            readonly: !graph.draft, preventEdit: !graph.draft,
            context: { default_campaign_id: this.campaign, default_kind: kind,
                default_sequence: Math.max(0, ...graph.nodes.map((n) => n.sequence || 0)) + 10 },
            onRecordSaved: () => this.reload(),
        });
    }

    connect(node, port) {
        this.state.linking = { node, port };
    }

    async select(node) {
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
            const values = link.port === "next"
                ? { next_id: node.id || false, finish_here: !node.id }
                : { [({ matched: "yes", timeout: "no" }[link.port] || link.port) + "_id"]: node.id || false };
            await this.orm.write("oducustomer.step", [link.node.id], values);
            await this.reload();
        } finally {
            this.state.busy = false;
        }
    }
}
registry.category("actions").add("oducustomer.workflow", WorkflowDesigner);

import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Many2XAutocomplete } from "@web/views/fields/relational_utils";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

function blank(kind) {
    switch (kind) {
        case "all":
        case "any":
            return { kind, children: [] };
        case "email":
            return { kind, metric: "accepted" };
        case "attribute":
            return { kind, key: "", op: "exists" };
        case "event":
            return { kind, name: "" };
        default:
            return { kind };
    }
}

class SmartRules extends Component {
    static template = "oducustomer.SmartRules";
    static components = { Many2XAutocomplete };
    props = useProps(standardFieldProps);

    setup() {
        this.orm = useService("orm");
        this.names = proxy({ segment: {}, campaign: {} });
        onWillStart(async () => {
            this.index = await this.orm.searchRead(
                "oducustomer.data.index", [["observations", ">", 0]],
                ["name", "event_name", "kind", "value_types"],
                { order: "observations desc", limit: 1500 }
            );
            await Promise.all(["segment", "campaign"].map(async (type) => {
                const ids = [...new Set(this.rows.map(({ node }) => node[type + "_id"]).filter(Boolean))];
                if (ids.length) {
                    const records = await this.orm.read("oducustomer." + type, ids, ["display_name"]);
                    for (const record of records) {
                        this.names[type][record.id] = record.display_name;
                    }
                }
            }));
        });
    }

    get root() {
        return this.props.record.data[this.props.name] || blank("all");
    }

    get rows() {
        const rows = [];
        const visit = (node, path) => {
            rows.push({ node, path, key: path.join("_") + "_" + node.kind });
            node.children?.forEach((child, i) => visit(child, [...path, i]));
        };
        visit(this.root, []);
        return rows;
    }

    options(type, eventName) {
        return this.index.filter((entry) =>
            entry.kind === type && (type !== "property" || entry.event_name === eventName)
        );
    }

    reference(row) {
        const type = row.node.kind === "segment" ? "segment" : "campaign";
        const model = "oducustomer." + type;
        const key = type + "_id";
        const label = type === "segment" ? _t("Choose a segment") : _t("Any campaign");
        return {
            resModel: model,
            fieldString: label,
            placeholder: label,
            activeActions: {},
            value: this.names[type][row.node[key]] || "",
            getDomain: () => type === "segment" && this.props.record.resId
                ? [["id", "!=", this.props.record.resId]] : [],
            update: async (records) => {
                const record = records?.[0];
                if (record) {
                    this.names[type][record.id] = record.display_name ||
                        (await this.orm.read(model, [record.id], ["display_name"]))[0].display_name;
                }
                this.patch(row, { [key]: record?.id });
            },
        };
    }

    change(row, callback) {
        const root = JSON.parse(JSON.stringify(this.root));
        const target = row.path.reduce((node, i) => node.children[i], root);
        callback(target, root);
        this.props.record.update({ [this.props.name]: root.children.length ? root : false });
    }

    patch(row, values) {
        this.change(row, (node) => {
            for (const [key, value] of Object.entries(values)) {
                if (value === undefined) {
                    delete node[key];
                } else {
                    node[key] = value;
                }
            }
        });
    }

    replace(row, kind) {
        this.change(row, (node) => {
            for (const key of Object.keys(node)) {
                delete node[key];
            }
            Object.assign(node, blank(kind));
        });
    }

    remove(row) {
        this.change(row, (_, root) => {
            const parent = row.path.slice(0, -1).reduce((node, i) => node.children[i], root);
            parent.children.splice(row.path.at(-1), 1);
        });
    }

    add(row, kind) {
        this.change(row, (node) => node.children.push(blank(kind)));
    }

    property(row, key) {
        this.patch(row, key
            ? { key, op: row.node.op || "exists" }
            : { key: undefined, op: undefined, value: undefined });
    }
}
registry.category("fields").add("oc_segment_rules", {
    component: SmartRules, supportedTypes: ["json"],
});

import { Component, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class ObjectField extends Component {
    static template = "oducustomer.ObjectField";
    props = useProps(standardFieldProps);

    get choices() {
        const { object_catalog: catalog, object_field: key } = this.props.record.data;
        if (this.props.name === "object_relation") {
            const model = this.props.record.data.object_model;
            const keys = new Set(["primary"]);
            if (model === "res.partner") {
                keys.add("parent_id");
            } else if (model === "sale.order") {
                keys.add("partner_invoice_id");
                keys.add("partner_shipping_id");
            }
            return this.props.record.fields.object_relation.selection.filter(([key]) => keys.has(key));
        }
        if (this.props.name === "object_field") {
            return Object.entries(catalog || {}).map(([name, item]) => [name, item.label + " · " + name]);
        }
        return catalog?.[key]?.choices || [];
    }

    get placeholder() {
        if (this.props.name === "object_field") {
            return this.props.record.data.object_action === "date" ? _t("Choose a field") : _t("Any available property");
        }
        return _t("Any value");
    }

    get value() {
        return this.props.record.data[this.props.name] || "";
    }

    get label() {
        return this.choices.find(([key]) => key === this.value)?.[1] || this.value || this.placeholder;
    }

    change(ev) {
        this.props.record.update({ [this.props.name]: ev.target.value || false });
    }
}

registry.category("fields").add("oc_object_field", { component: ObjectField, supportedTypes: ["char", "selection"] });

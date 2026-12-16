import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class BroadcastVolume extends Component {
    static template = "oducustomer.BroadcastVolume";
    props = useProps(standardFieldProps);

    get rows() {
        return this.props.record.data[this.props.name]?.rows;
    }

    get peak() {
        return this.rows.reduce((peak, row) => Math.max(peak, row.authorized), 1);
    }
}

registry.category("fields").add("oc_broadcast_volume", {
    component: BroadcastVolume,
    supportedTypes: ["json"],
});

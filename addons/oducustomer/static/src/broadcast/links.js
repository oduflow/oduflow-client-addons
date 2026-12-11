import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class BroadcastLinks extends Component {
    static template = "oducustomer.BroadcastLinks";
    props = useProps(standardFieldProps);

    get rows() {
        return this.props.record.data[this.props.name]?.rows;
    }
}

registry.category("fields").add("oc_broadcast_links", {
    component: BroadcastLinks,
    supportedTypes: ["json"],
});

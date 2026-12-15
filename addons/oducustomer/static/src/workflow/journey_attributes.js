import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class JourneyAttributes extends Component {
    static template = "oducustomer.JourneyAttributes";
    props = useProps(standardFieldProps);

    get rows() {
        const attributes = this.props.record.data[this.props.name] || {};
        return Object.entries(attributes).map(([key, value]) => ({
            key,
            value: typeof value === "string" ? value : JSON.stringify(value, null, 2),
        }));
    }
}

registry.category("fields").add("oducustomer_journey_attributes", {
    component: JourneyAttributes,
    supportedTypes: ["json"],
});

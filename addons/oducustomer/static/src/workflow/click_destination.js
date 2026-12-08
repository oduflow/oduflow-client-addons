import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class ClickDestination extends Component {
    static template = "oducustomer.ClickDestination";
    props = useProps(standardFieldProps);

    select(event) {
        this.props.record.update({ [this.props.name]: event.target.value || false });
    }
}
registry.category("fields").add("oc_click_destination", {
    component: ClickDestination, supportedTypes: ["char"],
});

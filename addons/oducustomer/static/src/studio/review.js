import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class EmailReview extends Component {
    static template = "oducustomer.EmailReview";
    props = useProps(standardFieldProps);

    get report() {
        return this.props.record.data[this.props.name];
    }
}

registry.category("fields").add("oc_email_review", {
    component: EmailReview,
    supportedTypes: ["json"],
});

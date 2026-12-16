import { Component, t, useProps, xml } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { formatInteger, formatPercentage } from "@web/views/fields/formatters";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class SignupSourceRate extends Component {
    props = useProps({ ...standardFieldProps, denominator: t.string() });
    static template = xml`
        <span class="text-nowrap">
            <t t-out="this.count"/> <span class="text-muted">(<t t-out="this.rate"/>)</span>
        </span>`;

    get count() {
        return formatInteger(this.props.record.data[this.props.name]);
    }

    get rate() {
        const { data } = this.props.record;
        const total = data[this.props.denominator];
        return total ? formatPercentage(data[this.props.name] / total, { digits: [16, 1] }) : "—";
    }
}

registry.category("fields").add("oc_signup_source_rate", {
    component: SignupSourceRate,
    supportedTypes: ["integer"],
    extractProps: ({ options }) => ({ denominator: options.denominator }),
});

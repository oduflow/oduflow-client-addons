import { Component, useProps, xml } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { CharField } from "@web/views/fields/char/char_field";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

class FormColor extends CharField {
    pickColor(ev) {
        this.props.record.update({ [this.props.name]: ev.target.value });
    }

    static template = xml`
        <div class="d-flex gap-2 align-items-center">
            <input type="color" class="form-control-color border rounded p-0" style="width:2.4rem;height:1.75rem"
                t-att-aria-label="this.props.record.fields[this.props.name].string"
                t-att-value="this.formattedValue" t-att-disabled="this.props.readonly"
                t-on-change="this.pickColor"/>
            <span t-if="this.props.readonly" t-out="this.formattedValue"/>
            <input t-else="" type="text" class="o_input font-monospace" style="max-width:7rem" maxlength="7"
                t-ref="this.input" t-att-id="this.props.id" placeholder="#345678"/>
        </div>`;
}

class FormPreview extends Component {
    props = useProps(standardWidgetProps);
    static template = "oducustomer.FormPreview";

    get form() { return this.props.record.data; }
    get inputStyle() {
        return `min-height:2.1rem;background:${this.color("input_background")};color:${this.color("input_text")};border:1px solid ${this.color("input_border")}`;
    }
    get buttonStyle() {
        return `background:${this.color("button_background")};color:${this.color("button_text")}`;
    }

    color(key) {
        const value = this.form[key];
        return /^#[a-f0-9]{6}$/i.test(value) ? value : "";
    }
}

registry.category("fields").add("oc_form_color", { component: FormColor, supportedTypes: ["char"] });
registry.category("view_widgets").add("oc_form_preview", { component: FormPreview });

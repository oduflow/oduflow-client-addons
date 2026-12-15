import { Component, signal, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

class StudioPalette extends Component {
    static template = "oducustomer.StudioPalette";
    props = useProps(standardWidgetProps);
    dialog = useService("dialog");
    components = [
        ["html", "title", _t("Text")],
        ["image", "image", _t("Image")],
        ["button", "text_ad", _t("Button")],
        ["columns", "view_column", _t("Two columns")],
        ["divider", "remove", _t("Divider")],
        ["product", "sell", _t("Product")],
        ["order", "receipt_long", _t("Order table")],
        ["logo", "badge", _t("Logo")],
        ["signature", "edit", _t("Signature")],
        ["recommendations", "shopping_bag", _t("Recommendations")],
    ];

    addBlock(kind, label) {
        this.dialog.add(FormViewDialog, {
            title: _t("New design block · %s", label),
            resModel: "oducustomer.design.block",
            context: { default_kind: kind },
            onRecordSaved: async (record) => {
                await this.props.record.data.block_ids.addNewRecord({
                    position: "bottom",
                    mode: "readonly",
                    context: {
                        default_block_id: record.resId,
                        default_placement: kind === "logo" ? "before" : "after",
                    },
                });
            },
        });
    }
}

class StudioPreview extends Component {
    static template = "oducustomer.StudioPreview";
    props = useProps(standardWidgetProps);
    mobile = signal(false);

    get data() {
        return this.props.record.data;
    }

    get document() {
        // The preview has no script, form, parent navigation or same-origin privileges.
        const head = `<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">
            <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src https: data:; style-src 'unsafe-inline'">
            <style>body{margin:0;padding:12px;font:15px/1.5 Arial,sans-serif;color:#243333;overflow-wrap:anywhere}
            img,table{max-width:100%}a{pointer-events:none}</style>`;
        return head + (this.data.preview_body || "");
    }
}

class StudioResults extends Component {
    static template = "oducustomer.StudioResults";
    props = useProps(standardWidgetProps);

    get rows() {
        return Object.entries(this.props.record.data.language_results || {}).sort();
    }
}

const widgets = registry.category("view_widgets");
widgets.add("oc_studio_palette", { component: StudioPalette });
widgets.add("oc_studio_preview", { component: StudioPreview });
widgets.add("oc_studio_results", { component: StudioResults });

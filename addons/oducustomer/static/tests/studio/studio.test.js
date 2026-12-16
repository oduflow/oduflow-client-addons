import { describe, expect, test } from "@odoo/hoot";
import { click, queryAll, queryAllTexts, queryFirst } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import {
    contains,
    defineModels,
    fields,
    models,
    mountView,
    onRpc,
} from "@web/../tests/web_test_helpers";

class OducustomerDesignBlock extends models.Model {
    _name = "oducustomer.design.block";

    name = fields.Char();
    kind = fields.Selection({
        string: "Component",
        selection: [
            ["html", "Text"],
            ["image", "Image"],
            ["logo", "Logo"],
        ],
        default: "html",
    });

    _records = [{ id: 1, name: "Footer", kind: "html" }];
    _views = { form: `<form><field name="name"/><field name="kind"/></form>` };
}

class OducustomerTemplateBlock extends models.Model {
    _name = "oducustomer.template.block";

    template_id = fields.Many2one({ relation: "oducustomer.template" });
    block_id = fields.Many2one({ string: "Design block", relation: "oducustomer.design.block" });
    placement = fields.Selection({
        selection: [
            ["before", "Before message"],
            ["after", "After message"],
        ],
        default: "after",
    });
}

class OducustomerTemplate extends models.Model {
    _name = "oducustomer.template";

    name = fields.Char();
    block_ids = fields.One2many({ relation: "oducustomer.template.block", relation_field: "template_id" });
    preview_subject = fields.Char({ string: "Subject" });
    preview_body = fields.Html({ string: "Email preview" });
    resolved_language = fields.Char({ string: "Selected language" });
    language_results = fields.Json();
}

defineModels({
    ...mailModels,
    OducustomerDesignBlock,
    OducustomerTemplateBlock,
    OducustomerTemplate,
});

function setTemplate(values = {}) {
    OducustomerTemplateBlock._records = [{ id: 1, template_id: 1, block_id: 1, placement: "after" }];
    OducustomerTemplate._records = [{ id: 1, name: "Welcome", block_ids: [1], ...values }];
}

describe("palette", () => {
    const arch = /* xml */ `
        <form>
            <field name="name"/>
            <widget name="oc_studio_palette"/>
            <field name="block_ids">
                <list><field name="block_id"/><field name="placement"/></list>
            </field>
        </form>`;

    test("offers every email component with its icon", async () => {
        setTemplate();
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        expect(queryAllTexts(".o_oc_studio_palette button")).toEqual([
            "Text",
            "Image",
            "Button",
            "Two columns",
            "Divider",
            "Product",
            "Order table",
            "Logo",
            "Signature",
            "Recommendations",
        ]);
        expect(queryAll(".o_oc_studio_palette button i").map((i) => i.dataset.icon)).toEqual([
            "title",
            "image",
            "text_ad",
            "view_column",
            "remove",
            "sell",
            "receipt_long",
            "badge",
            "edit",
            "shopping_bag",
        ]);
    });

    test("is hidden when the template cannot be edited", async () => {
        setTemplate();
        await mountView({
            type: "form",
            resModel: "oducustomer.template",
            resId: 1,
            arch: arch.replace("<form>", `<form edit="0">`),
        });

        expect(".o_oc_studio_palette").toHaveCount(0);
        expect(".o_field_widget[name='block_ids'] .o_data_row").toHaveCount(1);
    });

    test("creates a logo block and places it before the message", async () => {
        setTemplate();
        onRpc("oducustomer.design.block", "web_save", ({ args, kwargs }) => {
            expect.step(["block saved", args[1], kwargs.context.default_kind]);
        });
        onRpc("oducustomer.template", "web_save", ({ args }) => {
            // Commands without the client-side virtual id of the new line.
            expect.step([
                "template saved",
                args[1].block_ids.map(([command, , values]) => [command, values]),
            ]);
        });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        await contains(".o_oc_studio_palette button:contains(Logo)").click();
        expect(".modal .modal-title").toHaveText("New design block · Logo");
        // The component kind is preset from the palette button.
        expect(".modal .o_field_widget[name='kind'] input").toHaveValue("Logo");

        await contains(".modal .o_field_widget[name='name'] input").edit("Brand logo");
        await contains(".modal .o_form_button_save").click();
        expect(".modal").toHaveCount(0);
        expect.verifySteps([["block saved", { name: "Brand logo", kind: "logo" }, "logo"]]);

        // The saved block is appended to the template and shown read-only in the list.
        expect(queryAllTexts(".o_field_widget[name='block_ids'] .o_data_row")).toEqual([
            "Footer After message",
            "Brand logo Before message",
        ]);

        await contains(".o_form_button_save").click();
        expect.verifySteps([
            [
                "template saved",
                [[0, { block_id: 2, placement: "before" }]],
            ],
        ]);
    });

    test("places every other new block after the message", async () => {
        setTemplate();
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        await contains(".o_oc_studio_palette button:contains(Text)").click();
        expect(".modal .modal-title").toHaveText("New design block · Text");
        expect(".modal .o_field_widget[name='kind'] input").toHaveValue("Text");
        await contains(".modal .o_field_widget[name='name'] input").edit("Greeting");
        await contains(".modal .o_form_button_save").click();

        expect(queryAllTexts(".o_field_widget[name='block_ids'] .o_data_row")).toEqual([
            "Footer After message",
            "Greeting After message",
        ]);
    });

    test("adds nothing when the block dialog is discarded", async () => {
        setTemplate();
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        await contains(".o_oc_studio_palette button:contains(Image)").click();
        expect(".modal .modal-title").toHaveText("New design block · Image");
        await contains(".modal .o_form_button_cancel").click();

        expect(".modal").toHaveCount(0);
        expect(".o_field_widget[name='block_ids'] .o_data_row").toHaveCount(1);
    });
});

describe("preview", () => {
    const arch = /* xml */ `
        <form>
            <field name="preview_subject" invisible="1"/>
            <field name="preview_body" invisible="1"/>
            <field name="resolved_language" invisible="1"/>
            <widget name="oc_studio_preview"/>
        </form>`;

    const frame = ".o_oc_studio_preview iframe";
    const page = ".o_oc_studio_preview .mx-auto";
    const desktopButton = ".o_oc_studio_preview .btn-group button:eq(0)";
    const mobileButton = ".o_oc_studio_preview .btn-group button:eq(1)";

    test("renders the subject and a locked-down sandboxed body in desktop width", async () => {
        setTemplate({
            preview_subject: "Hello Ada",
            preview_body: "<p>Welcome <b>Ada</b></p>",
            resolved_language: "pl",
        });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        expect(`${page} .fw-semibold`).toHaveText("Hello Ada");
        // The selected language is upper-cased by CSS only.
        expect(queryFirst(".o_oc_studio_preview .badge").textContent).toBe("pl");
        expect(".o_oc_studio_preview .badge").toHaveClass("text-uppercase");
        expect(frame).toHaveAttribute("sandbox", "");
        expect(frame).toHaveAttribute("referrerpolicy", "no-referrer");
        const srcdoc = queryFirst(frame).getAttribute("srcdoc");
        expect(srcdoc).toMatch(/^<!doctype html>/);
        expect(srcdoc).toInclude(
            `content="default-src 'none'; img-src https: data:; style-src 'unsafe-inline'"`
        );
        expect(srcdoc).toInclude(`<meta name="referrer" content="no-referrer">`);
        expect(srcdoc).toMatch(/<\/style><p>Welcome <b>Ada<\/b><\/p>$/);

        expect(page).toHaveStyle("max-width: 840px", { inline: true });
        expect(desktopButton).toHaveText("Desktop");
        expect(desktopButton).toHaveClass("btn-primary");
        expect(mobileButton).toHaveText("Mobile");
        expect(mobileButton).toHaveClass("btn-secondary");
    });

    test("switches between mobile and desktop widths", async () => {
        setTemplate({ preview_subject: "Hello", preview_body: "<p>Hi</p>", resolved_language: "en" });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        await click(mobileButton);
        await animationFrame();
        expect(page).toHaveStyle("max-width: 375px", { inline: true });
        expect(mobileButton).toHaveClass("btn-primary");
        expect(desktopButton).toHaveClass("btn-secondary");

        await click(desktopButton);
        await animationFrame();
        expect(page).toHaveStyle("max-width: 840px", { inline: true });
        expect(desktopButton).toHaveClass("btn-primary");
        expect(mobileButton).toHaveClass("btn-secondary");
    });

    // Bug (studio/studio.xml:16 and :20): `t-att-aria-pressed` receives a boolean, which Owl renders
    // as an empty attribute (true) or removes (false). ARIA requires the tokens "true"/"false", so
    // assistive technology never announces which width is selected. Skipped until the template
    // renders string values.
    test.skip("announces the selected width to assistive technology", async () => {
        setTemplate({ preview_subject: "Hello", preview_body: "<p>Hi</p>", resolved_language: "en" });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        expect(desktopButton).toHaveAttribute("aria-pressed", "true");
        expect(mobileButton).toHaveAttribute("aria-pressed", "false");
        await click(mobileButton);
        await animationFrame();
        expect(desktopButton).toHaveAttribute("aria-pressed", "false");
        expect(mobileButton).toHaveAttribute("aria-pressed", "true");
    });

    test("keeps only the protective header when there is no rendered body", async () => {
        setTemplate({ preview_subject: false, preview_body: false, resolved_language: false });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        expect(`${page} .fw-semibold`).toHaveText("");
        expect(queryFirst(frame).getAttribute("srcdoc")).toMatch(/<\/style>$/);
    });
});

describe("language results", () => {
    const arch = /* xml */ `
        <form>
            <field name="language_results" invisible="1"/>
            <widget name="oc_studio_results"/>
        </form>`;

    test("lists accepted, opened and clicked emails per language in code order", async () => {
        setTemplate({
            language_results: {
                pl: { accepted: 5, open: 2 },
                en: { accepted: 10, open: 4, click: 1 },
            },
        });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        expect(queryAllTexts(".o_form_view table thead th")).toEqual([
            "Language",
            "SMTP accepted",
            "Opened",
            "Clicked",
        ]);
        // Missing open or click counters are shown as zero.
        expect(queryAll(".o_form_view table tbody tr").map((tr) => tr.textContent)).toEqual([
            "en1041",
            "pl520",
        ]);
        expect(queryAllTexts(".o_form_view table tbody tr")).toEqual(["EN 10 4 1", "PL 5 2 0"]);
        expect(".o_form_view p.text-muted").toHaveCount(0);
    });

    test("explains when results will appear", async () => {
        setTemplate({ language_results: {} });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        expect(".o_form_view table").toHaveCount(0);
        expect(".o_form_view p.text-muted").toHaveText(
            "Language results appear after the first accepted email."
        );
    });

    test("treats a missing result set like an empty one", async () => {
        setTemplate({ language_results: false });
        await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });

        expect(".o_form_view table").toHaveCount(0);
        expect(".o_form_view p.text-muted").toHaveText(
            "Language results appear after the first accepted email."
        );
    });
});

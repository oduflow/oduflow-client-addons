import { describe, expect, test } from "@odoo/hoot";
import { queryAll, queryAllTexts, queryOne } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import {
    contains,
    defineModels,
    fields,
    models,
    mountView,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import { browser } from "@web/core/browser/browser";

class OducustomerSignupField extends models.Model {
    _name = "oducustomer.signup.field";

    form_id = fields.Many2one({ relation: "oducustomer.signup.form" });
    name = fields.Char({ string: "Field label" });
    key = fields.Char({ string: "Attribute key" });
    url_parameter = fields.Char({ string: "Hidden URL parameter" });
}

class OducustomerSignupForm extends models.Model {
    _name = "oducustomer.signup.form";

    name = fields.Char({ string: "Form title" });
    description = fields.Text({ string: "Introduction" });
    input_background = fields.Char({ string: "Field background", default: "#ffffff" });
    input_text = fields.Char({ string: "Field text", default: "#292333" });
    input_border = fields.Char({ string: "Field border", default: "#968c9d" });
    button_background = fields.Char({ string: "Button background", default: "#543968" });
    button_text = fields.Char({ string: "Button text", default: "#ffffff" });
    header_text = fields.Text({ string: "Header" });
    footer_text = fields.Text({ string: "Footer" });
    preview_languages = fields.Json();
    service_header = fields.Text();
    service_footer = fields.Text();
    service_logo_url = fields.Char();
    public_url = fields.Char({ string: "Public link" });
    field_ids = fields.One2many({
        string: "Contact fields",
        relation: "oducustomer.signup.field",
        relation_field: "form_id",
    });
}

defineModels({ ...mailModels, OducustomerSignupField, OducustomerSignupForm });

// The relevant parts of the signup form editor ("Contact fields" and "Design" pages).
const arch = /* xml */ `
    <form>
        <field name="name"/>
        <field name="description"/>
        <field name="public_url" invisible="1"/>
        <field name="field_ids">
            <list editable="bottom"><field name="name"/><field name="key"/><field name="url_parameter"/></list>
        </field>
        <field name="preview_languages" invisible="1"/>
        <field name="service_header" invisible="1"/>
        <field name="service_logo_url" invisible="1"/>
        <field name="service_footer" invisible="1"/>
        <field name="input_background" widget="oc_form_color"/>
        <field name="input_text" widget="oc_form_color"/>
        <field name="input_border" widget="oc_form_color"/>
        <field name="button_background" widget="oc_form_color"/>
        <field name="button_text" widget="oc_form_color"/>
        <field name="header_text"/>
        <field name="footer_text"/>
        <widget name="oc_form_preview"/>
    </form>`;

const widget = ".o_widget_oc_form_preview";
const preview = ".o_oc_form_preview";
const select = `${widget} select`;

function previewLanguages({ current = "en" } = {}) {
    return {
        en: {
            name: "English",
            current: current === "en",
            email: "Email",
            consent: "I agree to receive emails.",
            send: "Subscribe",
            header: "",
            footer: "",
            title: "Newsletter",
            description: "Weekly news",
            labels: { first_name: "First name", city: "City" },
        },
        pl: {
            name: "Polski",
            current: current === "pl",
            email: "E-mail",
            consent: "Zgadzam się na wiadomości.",
            send: "Zapisz się",
            header: "Nagłówek",
            footer: "Stopka",
            title: "Biuletyn",
            description: "Wiadomości co tydzień",
            labels: { first_name: "Imię" },
        },
    };
}

function setForm(values = {}) {
    OducustomerSignupField._records = [
        { id: 1, form_id: 1, name: "First name", key: "first_name", url_parameter: false },
        { id: 2, form_id: 1, name: "Campaign", key: "campaign", url_parameter: "utm_campaign" },
        { id: 3, form_id: 1, name: "City", key: "city", url_parameter: false },
    ];
    OducustomerSignupForm._records = [
        {
            id: 1,
            name: "Newsletter",
            description: "Weekly news",
            input_background: "#ffffff",
            input_text: "#292333",
            input_border: "#968c9d",
            button_background: "#543968",
            button_text: "#ffffff",
            header_text: false,
            footer_text: false,
            preview_languages: previewLanguages(),
            service_header: "ACME Ltd",
            service_footer: "ACME, 1 Main Street",
            service_logo_url: "https://forms.example.com/forms/assets/logo/abc",
            public_url: "https://forms.example.com/forms/k3y",
            field_ids: [1, 2, 3],
            ...values,
        },
    ];
}

/** Texts of the direct blocks of the rendered form: email, fields and consent. */
function blocks() {
    return queryAllTexts(`${preview} > div > div`);
}

/** Colors (as computed by the browser) of the email input and the submit button. */
function colors() {
    const input = queryOne(`${preview} > div > div.rounded`).style;
    const button = queryOne(`${preview} span.d-inline-block`).style;
    return {
        input: [input.backgroundColor, input.color, input.borderColor],
        button: [button.backgroundColor, button.color],
    };
}

describe("color field", () => {
    test("edits a color with the picker or as hex text", async () => {
        setForm();
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        const field = ".o_field_widget[name='button_background']";
        expect(`${field} input[type='color']`).toHaveValue("#543968");
        expect(`${field} input[type='color']`).toHaveAttribute("aria-label", "Button background");
        expect(`${field} input[type='color']`).toBeEnabled();
        expect(`${field} input[type='text']`).toHaveValue("#543968");
        expect(`${field} input[type='text']`).toHaveAttribute("placeholder", "#345678");
        expect(`${field} input[type='text']`).toHaveAttribute("maxlength", "7");
        expect(colors().button).toEqual(["rgb(84, 57, 104)", "rgb(255, 255, 255)"]);

        // The picker writes the chosen color into the record at once.
        await contains(`${field} input[type='color']`).edit("#112233");
        expect(`${field} input[type='text']`).toHaveValue("#112233");
        expect(colors().button).toEqual(["rgb(17, 34, 51)", "rgb(255, 255, 255)"]);

        // Typing a hex value moves the picker as well.
        await contains(`${field} input[type='text']`).edit("#00ff00");
        expect(`${field} input[type='color']`).toHaveValue("#00ff00");
        expect(colors().button).toEqual(["rgb(0, 255, 0)", "rgb(255, 255, 255)"]);
    });

    test("shows the color as text with a locked picker when read-only", async () => {
        setForm();
        await mountView({
            type: "form",
            resModel: "oducustomer.signup.form",
            resId: 1,
            arch: arch.replace("<form>", `<form edit="0">`),
        });

        const field = ".o_field_widget[name='input_border']";
        expect(`${field} input[type='color']`).not.toBeEnabled();
        expect(`${field} input[type='color']`).toHaveValue("#968c9d");
        expect(`${field} input[type='text']`).toHaveCount(0);
        expect(`${field} span`).toHaveText("#968c9d");
    });
});

describe("form preview", () => {
    test("previews the saved form in the user's language with the current design", async () => {
        setForm();
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        expect(queryAllTexts(`${select} option`)).toEqual(["English", "Polski"]);
        expect(queryAll(`${select} option`).map((option) => option.value)).toEqual(["en", "pl"]);
        expect(select).toHaveValue("en");
        expect(preview).toHaveAttribute("lang", "en");

        // The service frame is used while the form has no own header or footer.
        // The test bundle moves template image sources to data-src (no network access).
        expect(`${preview} header img`).toHaveAttribute(
            "data-src",
            "https://forms.example.com/forms/assets/logo/abc"
        );
        expect(`${preview} header`).toHaveText("ACME Ltd");
        expect(`${preview} h3`).toHaveText("Newsletter");
        expect(`${preview} p`).toHaveText("Weekly news");
        // Hidden URL-parameter fields are not shown to visitors.
        expect(blocks()).toEqual([
            "Email",
            "contact@example.test",
            "First name",
            "City",
            "I agree to receive emails.",
        ]);
        expect(`${preview} span.d-inline-block`).toHaveText("Subscribe");
        expect(`${preview} footer`).toHaveText("ACME, 1 Main Street");
        expect(colors()).toEqual({
            input: ["rgb(255, 255, 255)", "rgb(41, 35, 51)", "rgb(150, 140, 157)"],
            button: ["rgb(84, 57, 104)", "rgb(255, 255, 255)"],
        });
        expect(queryAll(`${preview} .rounded.py-1`)).toHaveLength(3);
    });

    test("follows unsaved edits of the form text, fields and frame", async () => {
        setForm();
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        await contains(".o_field_widget[name='name'] input").edit("Product news");
        await contains(".o_field_widget[name='header_text'] textarea").edit("Our shop");
        await contains(".o_field_widget[name='footer_text'] textarea").edit("Unsubscribe anytime");
        await contains(".o_field_widget[name='field_ids'] .o_data_row:eq(0) .o_data_cell:eq(0)").click();
        await contains(".o_field_widget[name='field_ids'] .o_data_row:eq(0) [name='name'] input").edit(
            "Given name"
        );
        await contains(".o_field_widget[name='input_text'] input[type='color']").edit("#ff0000");

        expect(`${preview} h3`).toHaveText("Product news");
        expect(`${preview} header`).toHaveText("Our shop");
        expect(`${preview} footer`).toHaveText("Unsubscribe anytime");
        expect(blocks()).toEqual([
            "Email",
            "contact@example.test",
            "Given name",
            "City",
            "I agree to receive emails.",
        ]);
        expect(colors().input[1]).toBe("rgb(255, 0, 0)");
    });

    test("shows saved translations for another language and copies its link", async () => {
        setForm();
        patchWithCleanup(browser.navigator.clipboard, {
            async writeText(text) {
                expect.step(text);
            },
        });
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        expect(`${widget} .o_clipboard_button`).toHaveText("Copy language link");
        await contains(`${widget} .o_clipboard_button`).click();
        expect.verifySteps(["https://forms.example.com/forms/k3y?lang=en"]);

        await contains(select).select("pl");
        expect(preview).toHaveAttribute("lang", "pl");
        expect(`${preview} header`).toHaveText("Nagłówek");
        expect(`${preview} h3`).toHaveText("Biuletyn");
        expect(`${preview} p`).toHaveText("Wiadomości co tydzień");
        // A field label without a saved translation keeps its name.
        expect(blocks()).toEqual(["E-mail", "contact@example.test", "Imię", "City", "Zgadzam się na wiadomości."]);
        expect(`${preview} span.d-inline-block`).toHaveText("Zapisz się");
        expect(`${preview} footer`).toHaveText("Stopka");

        await contains(`${widget} .o_clipboard_button`).click();
        expect.verifySteps(["https://forms.example.com/forms/k3y?lang=pl"]);

        await contains(select).select("en");
        expect(`${preview} h3`).toHaveText("Newsletter");
        expect(`${preview} header`).toHaveText("ACME Ltd");
    });

    test("selects the language marked as current", async () => {
        setForm({ preview_languages: previewLanguages({ current: "pl" }) });
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        expect(select).toHaveValue("pl");
        expect(preview).toHaveAttribute("lang", "pl");
        // The current language shows the record values being edited, not the saved copy.
        expect(`${preview} h3`).toHaveText("Newsletter");
        expect(`${preview} header`).toHaveText("ACME Ltd");
        expect(blocks()).toEqual([
            "E-mail",
            "contact@example.test",
            "First name",
            "City",
            "Zgadzam się na wiadomości.",
        ]);
        expect(`${preview} span.d-inline-block`).toHaveText("Zapisz się");
    });

    test("falls back to English when no language is marked as current", async () => {
        setForm({ preview_languages: previewLanguages({ current: "none" }) });
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        expect(select).toHaveValue("en");
        expect(preview).toHaveAttribute("lang", "en");
        // English is then a saved translation: its copy, empty header and footer are shown.
        expect(`${preview} h3`).toHaveText("Newsletter");
        expect(`${preview} header`).toHaveText("");
        expect(`${preview} header img`).toHaveCount(1);
        expect(`${preview} footer`).toHaveCount(0);
    });

    test("uses the form's own header and footer and hides an empty frame", async () => {
        setForm({
            header_text: "Spring\nsale",
            footer_text: "See you",
            service_logo_url: false,
        });
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        expect(`${preview} header img`).toHaveCount(0);
        // Line breaks of the header are kept (white-space: pre-line).
        expect(queryOne(`${preview} header`).textContent.trim()).toBe("Spring\nsale");
        expect(`${preview} footer`).toHaveText("See you");

        await contains(".o_field_widget[name='header_text'] textarea").clear();
        await contains(".o_field_widget[name='footer_text'] textarea").clear();
        expect(`${preview} header`).toHaveText("ACME Ltd");
        expect(`${preview} footer`).toHaveText("ACME, 1 Main Street");
    });

    test("has no header, footer or link without a service frame or publication", async () => {
        setForm({
            service_header: false,
            service_footer: false,
            service_logo_url: false,
            public_url: false,
        });
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        expect(`${preview} header`).toHaveCount(0);
        expect(`${preview} footer`).toHaveCount(0);
        expect(`${widget} .o_clipboard_button`).toHaveCount(0);
        expect(`${preview} h3`).toHaveText("Newsletter");
    });

    test("ignores colors that are not six-digit hex codes", async () => {
        setForm({ input_background: "red", input_text: "#12345", button_background: "#abcdeg" });
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });

        expect(colors()).toEqual({
            input: ["", "", "rgb(150, 140, 157)"],
            button: ["", "rgb(255, 255, 255)"],
        });
    });

    test("previews a new form live before it has translations", async () => {
        setForm();
        onRpc("oducustomer.signup.form", "onchange", () => ({
            value: {
                name: false,
                input_background: "#ffffff",
                input_text: "#292333",
                input_border: "#968c9d",
                button_background: "#543968",
                button_text: "#ffffff",
                preview_languages: previewLanguages({ current: "none" }),
                service_header: "ACME Ltd",
                service_footer: false,
                service_logo_url: false,
                public_url: false,
            },
        }));
        await mountView({ type: "form", resModel: "oducustomer.signup.form", arch });

        // No language is current, but an unsaved form always shows what is being typed.
        expect(`${preview} header`).toHaveText("ACME Ltd");
        await contains(".o_field_widget[name='name'] input").edit("Launch list");
        expect(`${preview} h3`).toHaveText("Launch list");
        expect(blocks()).toEqual(["Email", "contact@example.test", "I agree to receive emails."]);
        expect(`${widget} .o_clipboard_button`).toHaveCount(0);
    });

    test("shows an empty English preview when no languages were computed", async () => {
        setForm({ preview_languages: false });
        await mountView({ type: "form", resModel: "oducustomer.signup.form", resId: 1, arch });
        await animationFrame();

        expect(`${select} option`).toHaveCount(0);
        expect(preview).toHaveAttribute("lang", "en");
        expect(`${preview} h3`).toHaveText("");
        expect(`${preview} span.d-inline-block`).toHaveText("");
        // Without the English copy the link still targets English.
        expect(`${widget} .o_clipboard_button`).toHaveCount(1);
    });
});

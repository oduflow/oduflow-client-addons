import { expect, test } from "@odoo/hoot";
import { queryAllTexts, queryOne } from "@odoo/hoot-dom";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import { defineModels, fields, models, mountView } from "@web/../tests/web_test_helpers";

class OducustomerTemplate extends models.Model {
    _name = "oducustomer.template";

    name = fields.Char();
    email_review = fields.Json();
}

defineModels({ ...mailModels, OducustomerTemplate });

const arch = /* xml */ `
    <form>
        <field name="email_review" nolabel="1" widget="oc_email_review"/>
    </form>`;

const widget = ".o_field_widget[name='email_review']";

async function mountTemplate(email_review) {
    OducustomerTemplate._records = [{ id: 1, name: "Welcome", email_review }];
    await mountView({ type: "form", resModel: "oducustomer.template", resId: 1, arch });
}

test("renders nothing while there is no review report", async () => {
    await mountTemplate(false);

    expect(widget).toHaveCount(1);
    expect(`${widget} .oc_email_review`).toHaveCount(0);
    expect(widget).toHaveText("");
});

test("confirms a clean template with its checked totals", async () => {
    await mountTemplate({ issues: [], errors: 0, links: 3, images: 2, languages: 2, variables: 4 });

    expect(`${widget} [role='status']`).toHaveClass("alert-success");
    expect(`${widget} [role='status']`).not.toHaveClass("alert-danger");
    expect(`${widget} [role='status'] h4`).toHaveText("No blocking issues");
    expect(queryAllTexts(`${widget} [role='status'] span`)).toEqual(["Errors 0", "Warnings 0"]);
    expect(queryAllTexts(`${widget} .oc_email_review > div:eq(1) span`)).toEqual([
        "Languages 2",
        "Variables 4",
        "Links 3",
        "Images 2",
    ]);
    expect(`${widget} .border-top`).toHaveCount(0);
});

test("blocks publication on errors and lists every issue with its details", async () => {
    await mountTemplate({
        issues: [
            {
                language: "pl",
                location: "Subject",
                message: "Unknown variable.",
                value: "{{profile.cty}}",
                error: true,
            },
            {
                language: "",
                location: "Message",
                message: "The image has no alternative text.",
                value: "",
                error: false,
            },
        ],
        errors: 1,
        links: 0,
        images: 1,
        languages: 1,
        variables: 1,
    });

    expect(`${widget} [role='status']`).toHaveClass("alert-danger");
    expect(`${widget} [role='status'] h4`).toHaveText("Fix errors before publishing");
    // Warnings are the issues that are not errors.
    expect(queryAllTexts(`${widget} [role='status'] span`)).toEqual(["Errors 1", "Warnings 1"]);

    const issues = `${widget} .border-top`;
    expect(issues).toHaveCount(2);
    expect(`${issues}:eq(0) .badge`).toHaveText("Error");
    expect(`${issues}:eq(0) .badge`).toHaveClass("text-bg-danger");
    // The language code is shown upper-cased by CSS; the source text is the code itself.
    expect(queryOne(`${issues}:eq(0) .fw-semibold`).textContent).toBe("pl");
    expect(`${issues}:eq(0) .fw-semibold`).toHaveClass("text-uppercase");
    expect(`${issues}:eq(0) .text-muted`).toHaveText("Subject");
    expect(`${issues}:eq(0) .flex-grow-1 > span`).toHaveText("Unknown variable.");
    expect(`${issues}:eq(0) code`).toHaveText("{{profile.cty}}");

    // A warning without language or value shows neither the language label nor the code block.
    expect(`${issues}:eq(1) .badge`).toHaveText("Warning");
    expect(`${issues}:eq(1) .badge`).toHaveClass("text-bg-warning");
    expect(`${issues}:eq(1) .fw-semibold`).toHaveCount(0);
    expect(`${issues}:eq(1) .text-muted`).toHaveText("Message");
    expect(`${issues}:eq(1) .flex-grow-1 > span`).toHaveText("The image has no alternative text.");
    expect(`${issues}:eq(1) code`).toHaveCount(0);
});

import { expect, test } from "@odoo/hoot";
import { queryAllTexts } from "@odoo/hoot-dom";
import { defineModels, fields, models, mountView } from "@web/../tests/web_test_helpers";

import { defineOducustomerModels } from "@oducustomer/../tests/oducustomer_test_helpers";

class OducustomerJourney extends models.Model {
    _name = "oducustomer.journey";

    attributes = fields.Json({ string: "Journey attributes" });
}

defineOducustomerModels();
defineModels([OducustomerJourney]);

const widget = ".o_field_widget[name='attributes']";

async function mountJourney(attributes) {
    OducustomerJourney._records = [{ id: 1, attributes }];
    await mountView({
        type: "form",
        resModel: "oducustomer.journey",
        resId: 1,
        arch: `<form><field name="attributes" widget="oducustomer_journey_attributes" readonly="1"/></form>`,
    });
}

test("lists each attribute with text as-is and other values as indented JSON", async () => {
    await mountJourney({
        plan: "pro",
        amount: 125,
        consent: false,
        order: { number: "SO001", lines: [1, 2] },
    });

    expect(queryAllTexts(`${widget} dt`)).toEqual(["plan", "amount", "consent", "order"]);
    const values = [...document.querySelectorAll(`${widget} dd`)].map((dd) => dd.textContent);
    expect(values).toEqual([
        "pro",
        "125",
        "false",
        '{\n  "number": "SO001",\n  "lines": [\n    1,\n    2\n  ]\n}',
    ]);
});

test("shows an empty list when the journey has no attributes", async () => {
    await mountJourney(false);

    expect(`${widget} dl`).toHaveCount(1);
    expect(`${widget} dt, ${widget} dd`).toHaveCount(0);
});

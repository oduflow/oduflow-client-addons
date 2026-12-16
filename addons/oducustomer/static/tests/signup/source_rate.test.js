import { expect, test } from "@odoo/hoot";
import { queryAllTexts } from "@odoo/hoot-dom";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import { defineModels, fields, models, mountView } from "@web/../tests/web_test_helpers";

class OducustomerSignupStat extends models.Model {
    _name = "oducustomer.signup.stat";

    source = fields.Char();
    submitted = fields.Integer({ string: "Submitted" });
    confirmed = fields.Integer({ string: "Email confirmed" });
    entered = fields.Integer({ string: "Entered a campaign" });
}

defineModels({ ...mailModels, OducustomerSignupStat });

// Same columns and options as the "Source statistics" page of the signup form.
const arch = /* xml */ `
    <list create="0" delete="0">
        <field name="source"/>
        <field name="submitted"/>
        <field name="confirmed" widget="oc_signup_source_rate" options="{'denominator': 'submitted'}"/>
        <field name="entered" widget="oc_signup_source_rate" options="{'denominator': 'confirmed'}"/>
    </list>`;

function rowTexts(index) {
    return queryAllTexts(`.o_data_row:eq(${index}) .o_data_cell`);
}

test("shows each count with its share of the configured denominator", async () => {
    OducustomerSignupStat._records = [
        { id: 1, source: "utm_source = newsletter", submitted: 4, confirmed: 3, entered: 1 },
        { id: 2, source: "Untagged", submitted: 2400, confirmed: 1200, entered: 1200 },
    ];
    await mountView({ type: "list", resModel: "oducustomer.signup.stat", arch });

    expect(".o_data_row").toHaveCount(2);
    // Confirmations are a share of submissions, entries a share of confirmations (one decimal at most).
    expect(rowTexts(0)).toEqual(["utm_source = newsletter", "4", "3 (75%)", "1 (33.3%)"]);
    expect(rowTexts(1)).toEqual(["Untagged", "2,400", "1,200 (50%)", "1,200 (100%)"]);
});

test("shows a dash instead of a rate when the denominator is zero", async () => {
    OducustomerSignupStat._records = [
        { id: 1, source: "utm_source = ads", submitted: 0, confirmed: 0, entered: 0 },
        { id: 2, source: "utm_source = blog", submitted: 5, confirmed: 0, entered: 0 },
    ];
    await mountView({ type: "list", resModel: "oducustomer.signup.stat", arch });

    expect(rowTexts(0)).toEqual(["utm_source = ads", "0", "0 (—)", "0 (—)"]);
    expect(rowTexts(1)).toEqual(["utm_source = blog", "5", "0 (0%)", "0 (—)"]);
    expect(".o_data_row:eq(1) .o_data_cell:eq(2) .text-muted").toHaveText("(0%)");
});

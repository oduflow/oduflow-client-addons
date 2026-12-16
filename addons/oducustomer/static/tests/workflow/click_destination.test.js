import { expect, test } from "@odoo/hoot";
import { queryAllTexts, queryAllValues, queryFirst } from "@odoo/hoot-dom";
import {
    clickSave,
    contains,
    defineModels,
    fields,
    models,
    mountView,
    onRpc,
} from "@web/../tests/web_test_helpers";

import { defineOducustomerModels } from "@oducustomer/../tests/oducustomer_test_helpers";

// Mirrors the click rule fields of oducustomer.condition (conditions.py).
class OducustomerCondition extends models.Model {
    _name = "oducustomer.condition";

    metric = fields.Char();
    click_destination = fields.Char({ string: "Clicked link" });
    click_options = fields.Json();
}

defineOducustomerModels();
defineModels([OducustomerCondition]);

const widget = ".o_field_widget[name='click_destination']";
const select = `${widget} select`;
const links = ["https://example.com/offer", "https://example.com/blog"];

async function mountRule(values, readonly = false) {
    OducustomerCondition._records = [{ id: 1, metric: "click", click_destination: false, click_options: links, ...values }];
    await mountView({
        type: "form",
        resModel: "oducustomer.condition",
        resId: 1,
        arch: `<form><field name="click_options" invisible="1"/>
            <field name="click_destination" widget="oc_click_destination" ${readonly ? 'readonly="1"' : ""}/></form>`,
    });
}

test("lets the user pick one of the tracked links or any tracked link", async () => {
    await mountRule();
    onRpc("oducustomer.condition", "web_save", ({ args }) => {
        expect.step(args[1]);
    });

    expect(queryAllTexts(`${select} option`)).toEqual(["Any tracked link", ...links]);
    expect(select).toHaveValue("");

    await contains(select).select(links[1]);
    await clickSave();
    await contains(select).select("");
    await clickSave();
    expect.verifySteps([{ click_destination: links[1] }, { click_destination: false }]);
});

test("keeps a link that is no longer tracked visible but not selectable", async () => {
    await mountRule({ click_destination: "https://example.com/old" });

    expect(queryAllValues(`${select} option`)).toEqual(["", "https://example.com/old", ...links]);
    expect(`${select} option:eq(1)`).toHaveText("https://example.com/old");
    expect(`${select} option:eq(1)`).toHaveAttribute("disabled");
    expect(select).toHaveValue("https://example.com/old");
});

test("selects the stored link when it is still tracked", async () => {
    await mountRule({ click_destination: links[0] });

    expect(`${select} option`).toHaveCount(3);
    expect(select).toHaveValue(links[0]);
    expect(queryFirst(`${select} option:eq(0)`).selected).toBe(false);
});

test("offers only any tracked link when the source email has no tracked links", async () => {
    await mountRule({ click_options: false });

    expect(queryAllTexts(`${select} option`)).toEqual(["Any tracked link"]);
});

test("shows the chosen link or any tracked link as text when read-only", async () => {
    await mountRule({ click_destination: links[0] }, true);
    expect(select).toHaveCount(0);
    expect(widget).toHaveText(links[0]);
});

test("shows any tracked link as text when read-only and no link is chosen", async () => {
    await mountRule({}, true);
    expect(select).toHaveCount(0);
    expect(widget).toHaveText("Any tracked link");
});

import { expect, test } from "@odoo/hoot";
import { queryAllTexts, queryAllValues } from "@odoo/hoot-dom";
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

// Mirrors the record trigger fields of oducustomer.campaign (object_trigger.py) read by the widget.
class OducustomerCampaign extends models.Model {
    _name = "oducustomer.campaign";

    name = fields.Char();
    state = fields.Selection({ selection: [["draft", "Draft"], ["running", "Running"]] });
    object_model = fields.Selection({
        string: "Odoo model",
        selection: [["res.partner", "Contact"], ["sale.order", "Sales Order"], ["account.move", "Journal Entry"]],
    });
    object_action = fields.Selection({
        string: "Start when",
        selection: [["created", "Record created"], ["updated", "Record updated"], ["date", "Record date"]],
    });
    object_relation = fields.Selection({
        string: "Related contact",
        selection: [
            ["primary", "Contact or customer"],
            ["parent_id", "Parent company"],
            ["partner_invoice_id", "Invoice address"],
            ["partner_shipping_id", "Delivery address"],
        ],
    });
    object_field = fields.Char({ string: "Watched field" });
    object_before = fields.Char({ string: "Previous value" });
    object_after = fields.Char({ string: "New value" });
    object_catalog = fields.Json();
}

defineOducustomerModels();
defineModels([OducustomerCampaign]);

const catalog = {
    city: { label: "City", choices: [] },
    active: { label: "Active", choices: [["true", "Yes"], ["false", "No"]] },
};

const arch = /* xml */ `
    <form>
        <field name="state" invisible="1"/>
        <field name="object_model"/>
        <field name="object_action"/>
        <field name="object_catalog" invisible="1"/>
        <field name="object_relation" widget="oc_object_field" readonly="state != 'draft'"/>
        <field name="object_field" widget="oc_object_field" readonly="state != 'draft'"/>
        <field name="object_before" widget="oc_object_field" invisible="object_action != 'updated' or not object_field" readonly="state != 'draft'"/>
        <field name="object_after" widget="oc_object_field" invisible="object_action != 'updated' or not object_field" readonly="state != 'draft'"/>
    </form>`;

const widget = (name) => `.o_field_widget[name='${name}']`;

async function mountCampaign(values) {
    OducustomerCampaign._records = [{
        id: 1, name: "Partner updates", state: "draft", object_model: "res.partner",
        object_action: "updated", object_relation: "primary", object_field: false,
        object_before: false, object_after: false, object_catalog: catalog, ...values,
    }];
    await mountView({ type: "form", resModel: "oducustomer.campaign", resId: 1, arch });
}

function expectSaved(expected) {
    onRpc("oducustomer.campaign", "web_save", ({ args }) => {
        expect.step(args[1]);
    });
    return async () => {
        await clickSave();
        expect.verifySteps([expected]);
    };
}

test("offers the parent company as the related contact of a contact record", async () => {
    await mountCampaign({ object_model: "res.partner" });
    const save = expectSaved({ object_relation: "parent_id" });

    const select = `${widget("object_relation")} select`;
    expect(`${select} option`).toHaveCount(2);
    expect(queryAllTexts(`${select} option`)).toEqual(["Contact or customer", "Parent company"]);
    expect(select).toHaveValue("primary");

    await contains(select).select("parent_id");
    await save();
});

test("offers the invoice and delivery addresses of a sales order", async () => {
    await mountCampaign({ object_model: "sale.order", object_relation: "partner_shipping_id" });

    const select = `${widget("object_relation")} select`;
    expect(queryAllValues(`${select} option`)).toEqual(["primary", "partner_invoice_id", "partner_shipping_id"]);
    expect(select).toHaveValue("partner_shipping_id");
});

test("offers only the customer for other source models", async () => {
    await mountCampaign({ object_model: "account.move" });

    expect(queryAllTexts(`${widget("object_relation")} select option`)).toEqual(["Contact or customer"]);
});

test("lists the catalog properties with their technical name and an optional placeholder", async () => {
    await mountCampaign();
    const save = expectSaved({ object_field: "city" });

    const select = `${widget("object_field")} select`;
    expect(queryAllTexts(`${select} option`)).toEqual(["Any available property", "City · city", "Active · active"]);
    expect(queryAllValues(`${select} option`)).toEqual(["", "city", "active"]);
    expect(select).toHaveValue("");
    expect(widget("object_before")).toHaveCount(0);

    await contains(select).select("city");
    // Previous/new value fields appear once a property is watched.
    expect(widget("object_before")).toHaveCount(1);
    expect(widget("object_after")).toHaveCount(1);
    await save();
});

test("requires a date field for a record date trigger and clears the choice with the placeholder", async () => {
    await mountCampaign({ object_action: "date", object_field: "city" });
    const save = expectSaved({ object_field: false });

    const select = `${widget("object_field")} select`;
    expect(`${select} option:first`).toHaveText("Choose a field");
    expect(select).toHaveValue("city");

    await contains(select).select("");
    await save();
});

test("shows only the placeholder when the model has no catalog", async () => {
    await mountCampaign({ object_catalog: false, object_field: "city" });

    expect(queryAllTexts(`${widget("object_field")} select option`)).toEqual(["Any available property"]);
    // Without a catalog the before/after values are free text.
    expect(`${widget("object_before")} input`).toHaveAttribute("placeholder", "Any value");
});

test("offers the selection values of the watched property as previous and new values", async () => {
    await mountCampaign({ object_field: "active", object_after: "true" });
    const save = expectSaved({ object_before: "false", object_after: false });

    const before = `${widget("object_before")} select`;
    const after = `${widget("object_after")} select`;
    expect(queryAllTexts(`${before} option`)).toEqual(["Any value", "Yes", "No"]);
    expect(before).toHaveValue("");
    expect(after).toHaveValue("true");

    await contains(before).select("false");
    await contains(after).select("");
    await save();
});

test("uses free text for previous and new values of a property without choices", async () => {
    await mountCampaign({ object_field: "city", object_before: "Paris" });
    const save = expectSaved({ object_before: false, object_after: "Lyon" });

    const before = `${widget("object_before")} input`;
    const after = `${widget("object_after")} input`;
    expect(before).toHaveValue("Paris");
    expect(after).toHaveValue("");
    expect(after).toHaveAttribute("placeholder", "Any value");

    await contains(before).clear();
    await contains(after).edit("Lyon");
    await save();
});

test("shows the chosen labels, raw values or placeholders once the campaign is no longer a draft", async () => {
    await mountCampaign({
        state: "running", object_relation: "parent_id", object_field: "active",
        object_before: "maybe", object_after: false,
    });

    expect(`${widget("object_relation")} select, ${widget("object_field")} select`).toHaveCount(0);
    expect(`${widget("object_relation")} span`).toHaveText("Parent company");
    expect(`${widget("object_field")} span`).toHaveText("Active · active");
    // A value that is no longer offered stays visible as stored.
    expect(`${widget("object_before")} span`).toHaveText("maybe");
    expect(`${widget("object_after")} span`).toHaveText("Any value");
});

test("shows the field placeholder for an unset watched field in read-only mode", async () => {
    await mountCampaign({ state: "running", object_action: "date" });

    expect(`${widget("object_field")} span`).toHaveText("Choose a field");
});

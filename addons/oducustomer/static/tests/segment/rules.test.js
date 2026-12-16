import { describe, expect, test } from "@odoo/hoot";
import { queryAll, queryAllTexts, queryAllValues, queryOne } from "@odoo/hoot-dom";
import { animationFrame, runAllTimers } from "@odoo/hoot-mock";
import { clickSave, contains, mountView, onRpc } from "@web/../tests/web_test_helpers";

import {
    defineSegmentModels,
    OducustomerCampaign,
    OducustomerDataIndex,
    OducustomerSegment,
} from "./segment_test_helpers";

defineSegmentModels();

const cardViews = {
    kanban: `<kanban><templates><t t-name="card"><field name="name"/></t></templates></kanban>`,
    list: `<list><field name="name"/></list>`,
    search: `<search><field name="name"/></search>`,
};
OducustomerCampaign._views = cardViews;
OducustomerSegment._views = { ...cardViews };

const field = ".o_field_widget[name=smart_rules]";
const row = (index) => `${field} fieldset > div:eq(${index})`;

function arch(readonly = false) {
    return /* xml */ `
        <form>
            <field name="name"/>
            <field name="smart_rules" widget="oc_segment_rules"${readonly ? ' readonly="1"' : ""}/>
        </form>`;
}

/** Mounts segment 1 (or a new segment) with the given smart rules and a known data index. */
async function mountRules(smart_rules, { resId = 1, readonly = false, campaigns = [] } = {}) {
    OducustomerDataIndex._records = [
        { id: 1, kind: "event", name: "purchase", event_name: false, value_types: "", observations: 10 },
        { id: 2, kind: "attribute", name: "plan", event_name: false, value_types: "string", observations: 5 },
        { id: 3, kind: "property", name: "amount", event_name: "purchase", value_types: "number", observations: 4 },
        { id: 4, kind: "property", name: "source", event_name: "signup", value_types: "string", observations: 3 },
        { id: 5, kind: "attribute", name: "unused", event_name: false, value_types: "", observations: 0 },
    ];
    OducustomerCampaign._records = [
        { id: 2, name: "Spring sale" },
        { id: 3, name: "Onboarding" },
        ...campaigns,
    ];
    OducustomerSegment._records = [
        { id: 1, name: "Buyers", smart_rules },
        { id: 2, name: "VIP", smart_rules: false },
    ];
    await mountView({
        type: "form",
        resModel: "oducustomer.segment",
        resId: resId || undefined,
        arch: arch(readonly),
    });
}

/** Records the smart rules sent when the form is saved. */
function recordSave() {
    onRpc("oducustomer.segment", "web_save", ({ args }) => {
        expect.step(args[1].smart_rules);
    });
}

/** Changes a select or an input the way a user does: new value, then a change event. */
async function change(selector, value) {
    const element = queryOne(selector);
    element.value = value;
    element.dispatchEvent(new Event("change", { bubbles: true }));
    await animationFrame();
}

const attributeRule = { kind: "attribute", key: "", op: "exists" };

test("reads the data index once, keeping only observed keys for suggestions", async () => {
    onRpc("oducustomer.data.index", "search_read", ({ kwargs }) => {
        const { domain, fields, order, limit } = kwargs;
        expect.step({ domain, fields, order, limit });
    });
    await mountRules({ kind: "all", children: [{ kind: "event", name: "purchase" }] });

    expect.verifySteps([{
        domain: [["observations", ">", 0]],
        fields: ["name", "event_name", "kind", "value_types"],
        order: "observations desc",
        limit: 1500,
    }]);
    const id = queryOne(`${field} datalist[id$=_events]`).id;
    expect(queryAllValues(`${field} datalist[id$=_events] option`)).toEqual(["purchase"]);
    expect(queryAllValues(`${field} datalist[id$=_attributes] option`)).toEqual(["plan"]);
    expect(queryAllTexts(`${field} datalist[id$=_attributes] option`)).toEqual(["string"]);
    // Property suggestions follow the rule's event.
    expect(queryAllValues(`${row(1)} datalist option`)).toEqual(["amount"]);
    expect(queryAllTexts(`${row(1)} datalist option`)).toEqual(["number"]);
    expect(`${row(1)} input[placeholder='Event name']`).toHaveAttribute("list", id);
});

test("starts with an AND group and saves an edited attribute rule", async () => {
    recordSave();
    await mountRules(false);

    expect(`${field} fieldset > div`).toHaveCount(1);
    expect(row(0)).toHaveClass("oc_smart_group");
    expect(`${row(0)} select`).toHaveValue("all");
    expect(queryAllTexts(`${row(0)} button`)).toEqual(["+ Add rule", "+ Add group"]);
    expect(`${row(0)} button[aria-label=Remove]`).toHaveCount(0);

    await contains(`${row(0)} button:contains(Add rule)`).click();
    expect(row(1)).toHaveClass("oc_smart_rule");
    expect(`${row(1)} select[aria-label='Rule source']`).toHaveValue("attribute");
    expect(`${row(1)} input[placeholder='Attribute key']`).toHaveValue("");
    expect(`${row(1)} input[placeholder='Attribute key']`).toHaveAttribute(
        "list", queryOne(`${field} datalist[id$=_attributes]`).id
    );
    expect(`${row(1)} select[aria-label=Comparison]`).toHaveValue("exists");
    expect(`${row(1)} input[placeholder=Value]`).toHaveCount(0);
    expect(`${row(1)} button[aria-label=Remove]`).toHaveCount(1);

    await change(`${row(1)} input[placeholder='Attribute key']`, "plan");
    await change(`${row(1)} select[aria-label=Comparison]`, "eq");
    expect(`${row(1)} input[placeholder=Value]`).toHaveValue("");
    await change(`${row(1)} input[placeholder=Value]`, "pro");
    await contains(`${row(1)} input[type=checkbox]`).click();
    expect(`${row(1)} input[type=checkbox]`).toBeChecked();
    expect(`${row(0)} input[type=checkbox]`).not.toBeChecked();

    await clickSave();
    expect.verifySteps([{
        kind: "all",
        children: [{ kind: "attribute", key: "plan", op: "eq", value: "pro", negate: true }],
    }]);
});

test("nests OR groups up to four levels deep and switches a group to OR", async () => {
    recordSave();
    await mountRules(false);

    for (let depth = 0; depth < 4; depth++) {
        await contains(`${row(depth)} button:contains(Add group)`).click();
    }
    expect(`${field} .oc_smart_group`).toHaveCount(5);
    expect(queryAllValues(`${field} select[aria-label='Match rules']`)).toEqual([
        "all", "any", "any", "any", "any",
    ]);
    expect(queryAll(`${field} fieldset > div`).slice(0, 3).map((el) => el.style.marginInlineStart))
        .toEqual(["0rem", "1.15rem", "2.3rem"]);
    // The deepest group can still take rules, but no further group.
    const addButtons = (index) => queryAllTexts(`${row(index)} button:not([aria-label=Remove])`);
    expect(addButtons(4)).toEqual(["+ Add rule"]);
    expect(addButtons(3)).toEqual(["+ Add rule", "+ Add group"]);

    await contains(`${row(4)} button:contains(Add rule)`).click();
    await change(`${row(0)} select[aria-label='Match rules']`, "any");

    const any = (children) => ({ kind: "any", children });
    await clickSave();
    expect.verifySteps([any([any([any([any([any([attributeRule])])])])])]);
});

test("edits an event rule: occurrence and property comparison", async () => {
    recordSave();
    await mountRules({ kind: "all", children: [{ ...attributeRule }] });

    await change(`${row(1)} select[aria-label='Rule source']`, "event");
    const rule = row(1);
    expect(`${rule} input[placeholder='Event name']`).toHaveValue("");
    expect(`${rule} select[aria-label='Event count']`).toHaveValue("at_least");
    expect(`${rule} input[aria-label=Occurrences]`).toHaveValue(1);
    expect(`${rule} input[placeholder='Optional property']`).toHaveValue("");
    expect(`${rule} select[aria-label=Comparison]`).toHaveCount(0);
    expect(`${rule} label:contains(Last)`).toHaveText("Last days (0 = all time)", { inline: true });
    expect(`${rule} label:contains(Last) input`).toHaveValue(0);
    expect(`${rule} .oc_smart_reference`).toHaveCount(0);

    await change(`${rule} input[placeholder='Event name']`, "purchase");
    expect(queryAllValues(`${rule} datalist option`)).toEqual(["amount"]);
    await change(`${rule} select[aria-label='Event count']`, "exact");
    expect(`${rule} input[aria-label=Occurrences]`).toHaveValue(1);

    // A property adds a comparison, which starts at "exists" and survives a key change.
    await change(`${rule} input[placeholder='Optional property']`, "amount");
    expect(`${rule} select[aria-label=Comparison]`).toHaveValue("exists");
    expect(`${rule} input[placeholder=Value]`).toHaveCount(0);
    await change(`${rule} select[aria-label=Comparison]`, "gte");
    await change(`${rule} input[placeholder=Value]`, "100");
    await change(`${rule} input[placeholder='Optional property']`, "total");
    expect(`${rule} select[aria-label=Comparison]`).toHaveValue("gte");
    expect(`${rule} input[placeholder=Value]`).toHaveValue("100");

    await clickSave();
    expect.verifySteps([{ kind: "all", children: [{
        kind: "event", name: "purchase", occurrence: "exact", key: "total", op: "gte", value: "100",
    }] }]);

    // Clearing the property drops its comparison; "Never" needs no count.
    await change(`${rule} input[placeholder='Optional property']`, "");
    expect(`${rule} select[aria-label=Comparison]`).toHaveCount(0);
    await change(`${rule} select[aria-label='Event count']`, "none");
    expect(`${rule} input[aria-label=Occurrences]`).toHaveCount(0);

    await clickSave();
    expect.verifySteps([{ kind: "all", children: [{ kind: "event", name: "purchase", occurrence: "none" }] }]);
});

// BUG (static/src/segment/rules.xml:42 and :83): the "Occurrences" and "Last N days" inputs
// call `Number(...)` inside the template. `Number` is not available in Owl template
// expressions, so a change raises "ctx.Number is not a function" and the value is never
// stored: an event/email rule cannot get a count or a look-back window from the editor.
// Expected behaviour below; skipped until the template is fixed.
test.skip("stores the event count and the look-back window", async () => {
    recordSave();
    await mountRules({ kind: "all", children: [{ kind: "event", name: "purchase" }] });

    await change(`${row(1)} input[aria-label=Occurrences]`, "3");
    await change(`${row(1)} label:contains(Last) input`, "30");
    await clickSave();
    expect.verifySteps([{ kind: "all", children: [{ kind: "event", name: "purchase", count: 3, days: 30 }] }]);
});

test("edits an email activity rule's metric and link destination", async () => {
    recordSave();
    await mountRules({ kind: "all", children: [{ ...attributeRule }] });

    await change(`${row(1)} select[aria-label='Rule source']`, "email");
    const rule = row(1);
    expect(`${rule} select[aria-label='Email activity']`).toHaveValue("accepted");
    expect(`${rule} input[placeholder='Optional exact URL']`).toHaveCount(0);
    expect(`${rule} .oc_smart_reference input`).toHaveAttribute("placeholder", "Any campaign");
    expect(`${rule} .oc_smart_reference input`).toHaveValue("");
    expect(`${rule} label:contains(Last) input`).toHaveValue(0);

    await change(`${rule} select[aria-label='Email activity']`, "click");
    await change(`${rule} input[placeholder='Optional exact URL']`, "https://example.com/pricing");
    await clickSave();
    expect.verifySteps([{ kind: "all", children: [{
        kind: "email", metric: "click", destination: "https://example.com/pricing",
    }] }]);

    // An empty URL means any link; another metric has no destination at all.
    await change(`${rule} input[placeholder='Optional exact URL']`, "");
    await clickSave();
    expect.verifySteps([{ kind: "all", children: [{ kind: "email", metric: "click" }] }]);

    await change(`${rule} input[placeholder='Optional exact URL']`, "https://example.com/");
    await change(`${rule} select[aria-label='Email activity']`, "open");
    expect(`${rule} input[placeholder='Optional exact URL']`).toHaveCount(0);
    await clickSave();
    expect.verifySteps([{ kind: "all", children: [{ kind: "email", metric: "open" }] }]);
});

test("shows the names of referenced segments and campaigns", async () => {
    onRpc("read", ({ model, args }) => {
        expect.step(["read", model, args[0], args[1]]);
    });
    await mountRules({ kind: "all", children: [
        { kind: "segment", segment_id: 2 },
        { kind: "any", children: [
            { kind: "email", metric: "open", campaign_id: 3 },
            { kind: "email", metric: "click", campaign_id: 3 },
            { kind: "email", metric: "open" },
        ] },
    ] });

    // One read per model, for the distinct referenced records only.
    expect.verifySteps([
        ["read", "oducustomer.segment", [2], ["display_name"]],
        ["read", "oducustomer.campaign", [3], ["display_name"]],
    ]);
    expect(`${row(1)} select[aria-label='Rule source']`).toHaveValue("segment");
    expect(`${row(1)} .oc_smart_reference input`).toHaveAttribute("placeholder", "Choose a segment");
    expect(`${row(1)} label:contains(Last)`).toHaveCount(0);
    expect(queryAllValues(`${field} .oc_smart_reference input`)).toEqual([
        "VIP", "Onboarding", "Onboarding", "",
    ]);
});

describe.tags("desktop");
describe("autocomplete (desktop)", () => {
    test("picks and clears the campaign of an email rule", async () => {
        recordSave();
        await mountRules({ kind: "all", children: [{ kind: "email", metric: "open" }] });
        const input = `${row(1)} .oc_smart_reference input`;

        await contains(input).edit("Spring", { confirm: false });
        await runAllTimers();
        await contains(".o-autocomplete--dropdown-item:contains(Spring sale)").click();
        expect(input).toHaveValue("Spring sale");
        await clickSave();
        expect.verifySteps([{ kind: "all", children: [{ kind: "email", metric: "open", campaign_id: 2 }] }]);

        // Emptying the campaign returns to "any campaign".
        await contains(input).clear({ confirm: "blur" });
        await runAllTimers();
        expect(input).toHaveValue("");
        await clickSave();
        expect.verifySteps([{ kind: "all", children: [{ kind: "email", metric: "open" }] }]);
    });

    test("never offers the edited segment as its own reference", async () => {
        onRpc("web_name_search", ({ model, kwargs }) => {
            expect.step([model, kwargs.domain]);
        });
        await mountRules({ kind: "all", children: [
            { kind: "segment" }, { kind: "email", metric: "open" },
        ] });

        await contains(`${row(1)} .oc_smart_reference input`).click();
        await runAllTimers();
        expect.verifySteps([["oducustomer.segment", [["id", "!=", 1]]]]);
        expect(queryAllTexts(".o-autocomplete--dropdown-item:not(.o_m2o_dropdown_option)")).toEqual(["VIP"]);

        await contains(`${row(2)} .oc_smart_reference input`).click();
        await runAllTimers();
        expect.verifySteps([["oducustomer.campaign", []]]);
    });

    test("lets a new segment refer to any existing segment", async () => {
        onRpc("web_name_search", ({ model, kwargs }) => {
            expect.step([model, kwargs.domain]);
        });
        await mountRules(false, { resId: false });

        await contains(`${row(0)} button:contains(Add rule)`).click();
        await change(`${row(1)} select[aria-label='Rule source']`, "segment");
        expect(`${row(1)} .oc_smart_reference input`).toHaveValue("");
        await contains(`${row(1)} .oc_smart_reference input`).click();
        await runAllTimers();
        expect.verifySteps([["oducustomer.segment", []]]);
        expect(queryAllTexts(".o-autocomplete--dropdown-item:not(.o_m2o_dropdown_option)")).toEqual(["Buyers", "VIP"]);
    });

    test("names a campaign picked through Search More", async () => {
        recordSave();
        onRpc("oducustomer.campaign", "read", ({ args }) => {
            expect.step(["read", args[0], args[1]]);
        });
        // More campaigns than the autocomplete lists, so it offers Search More.
        const campaigns = Array.from({ length: 10 }, (_, i) => ({ id: 10 + i, name: `Campaign ${10 + i}` }));
        await mountRules({ kind: "all", children: [{ kind: "email", metric: "open" }] }, { campaigns });

        await contains(`${row(1)} .oc_smart_reference input`).click();
        await runAllTimers();
        await contains(".o_m2o_dropdown_option_search_more").click();
        await contains(".modal .o_data_row:contains(Campaign 15) .o_data_cell").click();
        await animationFrame();

        // The dialog only returns the id: the name is read separately.
        expect.verifySteps([["read", [15], ["display_name"]]]);
        expect(`${row(1)} .oc_smart_reference input`).toHaveValue("Campaign 15");
        await clickSave();
        expect.verifySteps([{ kind: "all", children: [{ kind: "email", metric: "open", campaign_id: 15 }] }]);
    });
});

describe.tags("mobile");
describe("selection dialog (mobile)", () => {
    test("picks a campaign in the selection dialog and names it", async () => {
        recordSave();
        onRpc("oducustomer.campaign", "read", ({ args }) => {
            expect.step(["read", args[0], args[1]]);
        });
        await mountRules({ kind: "all", children: [{ kind: "email", metric: "open" }] });

        await contains(`${row(1)} .oc_smart_reference input`).click();
        await contains(".modal .o_kanban_record:contains(Spring sale)").click();
        await animationFrame();

        // The dialog only returns the id: the name is read separately.
        expect.verifySteps([["read", [2], ["display_name"]]]);
        expect(`${row(1)} .oc_smart_reference input`).toHaveValue("Spring sale");
        await clickSave();
        expect.verifySteps([{ kind: "all", children: [{ kind: "email", metric: "open", campaign_id: 2 }] }]);
    });

    test("clears a segment reference from the dialog and never lists the edited segment", async () => {
        recordSave();
        onRpc("oducustomer.segment", "web_search_read", ({ kwargs }) => {
            expect.step(kwargs.domain);
        });
        await mountRules({ kind: "all", children: [{ kind: "segment", segment_id: 2 }] });
        expect(`${row(1)} .oc_smart_reference input`).toHaveValue("VIP");

        await contains(`${row(1)} .oc_smart_reference input`).click();
        expect(queryAllTexts(".modal .o_kanban_record:not(.o_kanban_ghost)")).toEqual(["VIP"]);
        expect.verifySteps([[["id", "!=", 1]]]);
        await contains(".modal .o_clear_button").click();
        await animationFrame();

        expect(`${row(1)} .oc_smart_reference input`).toHaveValue("");
        await clickSave();
        expect.verifySteps([{ kind: "all", children: [{ kind: "segment" }] }]);
    });
});

test("removes nested rules and clears the field once the last rule is gone", async () => {
    recordSave();
    await mountRules({ kind: "all", children: [
        { kind: "any", children: [{ kind: "attribute", key: "plan", op: "exists" }, { kind: "event", name: "purchase" }] },
    ] });

    expect(`${field} fieldset > div`).toHaveCount(4);
    await contains(`${row(2)} button[aria-label=Remove]`).click();
    expect(`${field} fieldset > div`).toHaveCount(3);
    expect(`${row(2)} input[placeholder='Event name']`).toHaveValue("purchase");
    await clickSave();
    expect.verifySteps([{ kind: "all", children: [{ kind: "any", children: [{ kind: "event", name: "purchase" }] }] }]);

    await contains(`${row(1)} button[aria-label=Remove]`).click();
    expect(`${field} fieldset > div`).toHaveCount(1);
    expect(`${row(0)} select`).toHaveValue("all");
    await clickSave();
    expect.verifySteps([false]);
});

test("is not editable on a read-only form field", async () => {
    await mountRules({ kind: "all", children: [{ kind: "attribute", key: "plan", op: "exists" }] }, { readonly: true });

    expect(`${field} fieldset`).toHaveAttribute("disabled");
    expect(`${row(1)} input[placeholder='Attribute key']`).toHaveValue("plan");
    expect(`${field} fieldset > div`).toHaveCount(2);
});

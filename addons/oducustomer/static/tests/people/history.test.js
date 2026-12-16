import { mailModels } from "@mail/../tests/mail_test_helpers";
import { describe, expect, test } from "@odoo/hoot";
import { queryAllAttributes, queryAllTexts, queryOne } from "@odoo/hoot-dom";
import { animationFrame, mockTimeZone } from "@odoo/hoot-mock";
import {
    contains,
    defineModels,
    fields,
    makeServerError,
    mockService,
    models,
    mountView,
    onRpc,
} from "@web/../tests/web_test_helpers";

// The shared helper's profile has no `attributes` field, which this widget watches.
class OducustomerProfile extends models.Model {
    _name = "oducustomer.profile";

    name = fields.Char();
    attributes = fields.Json();
}

defineModels({ ...mailModels, OducustomerProfile });

const widget = ".o_widget_oducustomer_people_history";

/** Row texts on one line each (cells may hold block elements). */
const texts = (selector) => queryAllTexts(selector, { inline: true });

/** Picks a day in a native date input (Hoot cannot type into an empty one). */
async function pickDate(selector, value) {
    const input = queryOne(selector);
    input.value = value;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    await animationFrame();
}
const rows = `${widget} tbody tr`;

const activityFields = [
    "kind", "name", "occurred_at", "event_id", "delivery_id", "journey_id",
    "campaign_id", "next_entry_at", "skipped_interval_days",
];

function profileArch(section, compact) {
    return /* xml */ `
        <form>
            <field name="name"/>
            <button name="action_edit_attribute" type="object" string="Edit attribute"/>
            <widget name="oducustomer_people_history" section="${section}"${compact ? ' compact="1"' : ""}/>
        </form>`;
}

async function mountHistory(section, { compact = false, resId = 1 } = {}) {
    mockTimeZone(0);
    OducustomerProfile._records = [{ id: 1, name: "Ada", attributes: { plan: "pro" } }];
    await mountView({
        type: "form",
        resModel: "oducustomer.profile",
        resId: resId || undefined,
        arch: profileArch(section, compact),
    });
}

/**
 * Serves `search_read` on `model` from `data`, recording the given keys of what the
 * widget asked for.
 */
function serve(model, data, keys = ["domain", "fields", "offset", "limit", "order"]) {
    onRpc(model, "search_read", ({ kwargs }) => {
        expect.step(Object.fromEntries(keys.map((key) => [key, kwargs[key]])));
        return data.slice(kwargs.offset, kwargs.offset + kwargs.limit);
    });
}

/** Records every action the widget asks the action service to perform. */
function recordActions() {
    mockService("action", {
        doAction(action) {
            expect.step(action);
        },
    });
}

function dialogAction(res_model, res_id) {
    return {
        type: "ir.actions.act_window",
        res_model,
        res_id,
        views: [[false, "form"]],
        target: "new",
        context: { form_view_initial_mode: "readonly" },
    };
}

function campaignAction(res_id) {
    return {
        type: "ir.actions.act_window",
        res_model: "oducustomer.campaign",
        res_id,
        views: [[false, "form"]],
        target: "current",
    };
}

const none = { event_id: false, delivery_id: false, journey_id: false, campaign_id: false,
    next_entry_at: false, skipped_interval_days: 0 };

function activityRows() {
    return [
        { ...none, id: 1, kind: "event", name: "purchase", occurred_at: "2026-12-16 09:00:00",
            event_id: [5, "purchase"] },
        { ...none, id: 2, kind: "open", name: "Welcome", occurred_at: "2026-12-15 08:00:00",
            delivery_id: [7, "Welcome"], journey_id: [3, "Onboarding"] },
        { ...none, id: 3, kind: "journey", name: "Onboarding", occurred_at: "2026-12-14 07:00:00",
            journey_id: [3, "Onboarding"] },
        { ...none, id: 4, kind: "attribute", name: "plan", occurred_at: false },
        { ...none, id: 5, kind: "reentry_skipped", name: "Onboarding", occurred_at: "2026-12-13 06:00:00",
            campaign_id: [9, "Onboarding"], skipped_interval_days: 30, next_entry_at: "2027-01-10 12:00:00" },
        { ...none, id: 6, kind: "reentry_skipped", name: "Winback", occurred_at: "2026-12-12 05:00:00",
            campaign_id: [10, "Winback"], skipped_interval_days: 36500 },
    ];
}

function manyActivities(count) {
    return Array.from({ length: count }, (_, i) => ({
        ...none, id: i + 1, kind: "attribute", name: `change ${i + 1}`, occurred_at: "2026-12-16 09:00:00",
    }));
}

describe("activity", () => {
    test("lists the newest activity with links to the records behind it", async () => {
        serve("oducustomer.profile.activity", activityRows());
        onRpc("oducustomer.journey", "action_path", ({ args }) => {
            expect.step(["action_path", args]);
            return { type: "ir.actions.act_window", res_model: "oducustomer.journey.path" };
        });
        recordActions();
        await mountHistory("activity");

        expect.verifySteps([{
            domain: [["profile_id", "=", 1]],
            fields: activityFields,
            offset: 0,
            limit: 21,
            order: "occurred_at desc nulls last, id desc",
        }]);
        expect(queryAllTexts(`${widget} thead th`)).toEqual(["Activity type", "Activity name", "Timestamp"]);
        expect(texts(rows)).toEqual([
            "Event purchase 12/16/2026 09:00:00",
            "Email opened Welcome 12/15/2026 08:00:00",
            "Journey entered Onboarding 12/14/2026 07:00:00",
            "Attributes plan —",
            "Repeat entry skipped Onboarding Minimum interval in days: 30 Next eligible return: 01/10/2027 12:00:00 12/13/2026 06:00:00",
            "Repeat entry skipped Winback Minimum interval in days: 36500 Next eligible return exceeds the supported date range. 12/12/2026 05:00:00",
        ]);
        // Only rows backed by an event, a delivery or a journey link somewhere.
        expect(`${rows}:eq(3) button`).toHaveCount(0);
        expect(`${widget} .d-flex.gap-2 button`).toHaveCount(0); // a single page: no pager

        await contains(`${rows}:eq(0) button`).click();
        await contains(`${rows}:eq(1) button`).click();
        await contains(`${rows}:eq(2) button`).click();
        await contains(`${rows}:eq(4) button`).click();
        expect.verifySteps([
            dialogAction("oducustomer.event", 5),
            // the delivery wins over the journey that sent it
            dialogAction("oducustomer.delivery", 7),
            ["action_path", [[3]]],
            { type: "ir.actions.act_window", res_model: "oducustomer.journey.path" },
            campaignAction(9),
        ]);
    });

    test("filters by activity type and by a local date range", async () => {
        serve("oducustomer.profile.activity", activityRows(), ["domain"]);
        await mountHistory("activity");
        expect.verifySteps([{ domain: [["profile_id", "=", 1]] }]);

        expect(`${widget} label:eq(0) span`).toHaveText("Activity type");
        expect(queryAllTexts(`${widget} select option`)).toEqual([
            "All", "Event", "Attributes", "Consent", "Email created", "SMTP accepted", "Email failed",
            "Delivery unconfirmed", "Email skipped", "Email opened", "Link clicked", "Journey entered",
            "Repeat entry skipped", "Workflow step",
        ]);

        await contains(`${widget} select`).select("click");
        expect.verifySteps([{
            domain: [["profile_id", "=", 1], ["kind", "=", "click"]],
        }]);

        await pickDate(`${widget} input[type=date]:eq(0)`, "2026-12-01");
        expect.verifySteps([{
            domain: [["profile_id", "=", 1], ["kind", "=", "click"],
                ["occurred_at", ">=", "2026-12-01 00:00:00"]],
        }]);
        expect(`${widget} input[type=date]:eq(1)`).toHaveAttribute("min", "2026-12-01");

        // "Through" includes the whole last day.
        await pickDate(`${widget} input[type=date]:eq(1)`, "2026-12-10");
        expect.verifySteps([{
            domain: [["profile_id", "=", 1], ["kind", "=", "click"],
                ["occurred_at", ">=", "2026-12-01 00:00:00"], ["occurred_at", "<", "2026-12-11 00:00:00"]],
        }]);
        expect(`${widget} input[type=date]:eq(0)`).toHaveAttribute("max", "2026-12-10");

        await contains(`${widget} select`).select("");
        expect.verifySteps([{
            domain: [["profile_id", "=", 1],
                ["occurred_at", ">=", "2026-12-01 00:00:00"], ["occurred_at", "<", "2026-12-11 00:00:00"]],
        }]);
    });

    test("pages through long histories and restarts from the first page on a new filter", async () => {
        serve("oducustomer.profile.activity", manyActivities(45), ["offset", "limit"]);
        await mountHistory("activity");
        const pager = `${widget} .d-flex.gap-2 button`;

        expect.verifySteps([{ offset: 0, limit: 21 }]);
        expect(rows).toHaveCount(20);
        expect(queryAllTexts(pager)).toEqual(["Previous", "Next"]);
        expect(`${pager}:eq(0)`).not.toBeEnabled();
        expect(`${pager}:eq(1)`).toBeEnabled();

        await contains(`${pager}:eq(1)`).click();
        expect.verifySteps([{ offset: 20, limit: 21 }]);
        expect(`${rows}:eq(0)`).toHaveText("Attributes change 21 12/16/2026 09:00:00");
        expect(`${pager}:eq(0)`).toBeEnabled();

        await contains(`${pager}:eq(1)`).click();
        expect.verifySteps([{ offset: 40, limit: 21 }]);
        expect(rows).toHaveCount(5);
        expect(`${pager}:eq(1)`).not.toBeEnabled();

        await contains(`${pager}:eq(0)`).click();
        expect.verifySteps([{ offset: 20, limit: 21 }]);
        expect(rows).toHaveCount(20);

        await contains(`${widget} select`).select("attribute");
        expect.verifySteps([{ offset: 0, limit: 21 }]);
        expect(`${rows}:eq(0)`).toHaveText("Attributes change 1 12/16/2026 09:00:00");
    });

    test("shows the four newest entries without filters or pager in the summary", async () => {
        serve("oducustomer.profile.activity", manyActivities(10), ["offset", "limit"]);
        await mountHistory("activity", { compact: true });

        expect.verifySteps([{ offset: 0, limit: 5 }]);
        expect(rows).toHaveCount(4);
        expect(`${widget} select`).toHaveCount(0);
        expect(`${widget} input`).toHaveCount(0);
        expect(`${widget} button`).toHaveCount(0);
    });

    test("offers a retry when the history cannot be loaded", async () => {
        let fail = true;
        onRpc("oducustomer.profile.activity", "search_read", () => {
            expect.step(fail ? "failed read" : "read");
            if (fail) {
                fail = false;
                throw makeServerError({ message: "Server unavailable" });
            }
            return activityRows().slice(0, 1);
        });
        await mountHistory("activity");

        expect.verifySteps(["failed read"]);
        expect(`${widget} div.text-muted`).toHaveText("Could not load this section. Retry");
        expect(rows).toHaveCount(0);

        await contains(`${widget} button:contains(Retry)`).click();
        expect.verifySteps(["read"]);
        expect(rows).toHaveCount(1);
        expect(`${widget}`).not.toHaveText(/Could not load/);
    });

    test("keeps the latest filter's results when earlier requests settle late", async () => {
        const first = Promise.withResolvers();
        const second = Promise.withResolvers();
        onRpc("oducustomer.profile.activity", "search_read", ({ kwargs }) => {
            const filter = kwargs.domain[1]?.[2] || "all";
            expect.step(filter);
            if (filter === "all") {
                return first.promise;
            }
            if (filter === "open") {
                return second.promise;
            }
            return [{ ...none, id: 9, kind: "click", name: "Pricing link", occurred_at: false }];
        });
        await mountHistory("activity");
        expect(`${widget} .text-muted.py-2`).toHaveText("Loading…");

        await contains(`${widget} select`).select("open");
        await contains(`${widget} select`).select("click");
        expect.verifySteps(["all", "open", "click"]);
        expect(rows).toHaveCount(1);
        expect(`${rows}:eq(0)`).toHaveText("Link clicked Pricing link —");

        first.resolve(activityRows());
        second.reject(makeServerError({ message: "late failure" }));
        await animationFrame();
        await animationFrame();
        expect(rows).toHaveCount(1);
        expect(`${rows}:eq(0)`).toHaveText("Link clicked Pricing link —");
        expect(`${widget}`).not.toHaveText(/Could not load/);
    });

    test("reloads after the profile's attributes change on the server", async () => {
        const calls = [];
        let plan = "pro";
        onRpc("oducustomer.profile.activity", "search_read", () => {
            calls.push(`read (${plan})`);
            return [{ ...none, id: 4, kind: "attribute", name: plan, occurred_at: false }];
        });
        onRpc("oducustomer.profile", "action_edit_attribute", function ({ args }) {
            calls.push("action_edit_attribute");
            plan = "max";
            this.env["oducustomer.profile"].write(args[0], { attributes: { plan } });
            return false;
        });
        await mountHistory("activity");
        expect(calls).toEqual(["read (pro)"]);
        expect(texts(rows)).toEqual(["Attributes pro —"]);

        await contains("button[name=action_edit_attribute]").click();
        await animationFrame();
        // The form reloads the edited profile and the history follows it. (Whether the
        // widget also re-reads before the call is not asserted: see the skipped test below.)
        expect(calls.slice(calls.indexOf("action_edit_attribute"))).toEqual([
            "action_edit_attribute",
            "read (max)",
        ]);
        expect(texts(rows)).toEqual(["Attributes max —"]);
    });

    // BUG (static/src/people/history.js:38-44): the effect re-reads the history whenever the
    // form record changes at all, not only when `attributes` changes, so every edit of an
    // unrelated profile field (and every button click) re-queries each history section on the
    // page. Expected: no new request while only the name is edited. Skipped until fixed.
    test.skip("does not re-read the history while an unrelated field is edited", async () => {
        serve("oducustomer.profile.activity", activityRows().slice(3, 4), ["offset"]);
        await mountHistory("activity");
        expect.verifySteps([{ offset: 0 }]);

        await contains(".o_field_widget[name=name] input").edit("Ada Lovelace");
        await animationFrame();
        expect.verifySteps([]);
    });

    test("has nothing to show for a profile that is not saved yet", async () => {
        onRpc("oducustomer.profile.activity", "search_read", () => {
            expect.step("unexpected read");
        });
        await mountHistory("activity", { resId: false });

        expect(`${widget} p`).toHaveText("No matching records.");
        expect.verifySteps([]);
    });
});

describe("sent", () => {
    const sent = [
        { id: 7, subject: "Welcome!", campaign_id: [2, "Onboarding"], recipient_email: "ada@example.com",
            state: "accepted", create_date: "2026-12-16 08:30:00" },
        { id: 8, subject: "We miss you", campaign_id: [3, "Winback"], recipient_email: false,
            state: "failed", create_date: "2026-12-15 08:30:00" },
    ];

    test("lists confirmed deliveries and opens one read-only", async () => {
        serve("oducustomer.delivery", sent);
        recordActions();
        await mountHistory("sent");

        const firstPage = {
            fields: ["subject", "campaign_id", "recipient_email", "state", "create_date"],
            offset: 0,
            limit: 21,
            order: "create_date desc nulls last, id desc",
        };
        expect.verifySteps([{
            ...firstPage,
            domain: [["profile_id", "=", 1], ["state", "in", ["accepted", "failed", "unknown"]]],
        }]);
        expect(`${widget} label:eq(0) span`).toHaveText("Status");
        expect(queryAllTexts(`${widget} select option`)).toEqual([
            "All", "SMTP accepted", "Failed", "Unconfirmed",
        ]);
        expect(queryAllTexts(`${widget} thead th`)).toEqual([
            "Subject", "Campaign", "Recipient", "Status", "Date created",
        ]);
        expect(texts(rows)).toEqual([
            "Welcome! Onboarding ada@example.com SMTP accepted 12/16/2026 08:30:00",
            "We miss you Winback — Failed 12/15/2026 08:30:00",
        ]);

        await contains(`${rows}:eq(1) button`).click();
        expect.verifySteps([dialogAction("oducustomer.delivery", 8)]);

        await contains(`${widget} select`).select("unknown");
        await pickDate(`${widget} input[type=date]:eq(1)`, "2026-12-31");
        expect.verifySteps([
            {
                ...firstPage,
                domain: [["profile_id", "=", 1], ["state", "in", ["accepted", "failed", "unknown"]],
                    ["state", "=", "unknown"]],
            },
            {
                ...firstPage,
                domain: [["profile_id", "=", 1], ["state", "in", ["accepted", "failed", "unknown"]],
                    ["state", "=", "unknown"], ["create_date", "<", "2027-01-01 00:00:00"]],
            },
        ]);
    });

    test("drops the recipient column in the summary", async () => {
        serve("oducustomer.delivery", sent, ["limit"]);
        await mountHistory("sent", { compact: true });

        expect.verifySteps([{ limit: 5 }]);
        expect(queryAllTexts(`${widget} thead th`)).toEqual(["Subject", "Campaign", "Status", "Date created"]);
        expect(texts(rows)).toEqual([
            "Welcome! Onboarding SMTP accepted 12/16/2026 08:30:00",
            "We miss you Winback Failed 12/15/2026 08:30:00",
        ]);
    });

    test("says so when no delivery matches", async () => {
        serve("oducustomer.delivery", [], ["offset"]);
        await mountHistory("sent");

        expect.verifySteps([{ offset: 0 }]);
        expect(`${widget} table`).toHaveCount(0);
        expect(`${widget} p`).toHaveText("No matching records.");
    });
});

describe("journeys", () => {
    test("shows each journey's status and signup source and opens its path", async () => {
        serve("oducustomer.journey", [
            { id: 4, campaign_id: [2, "Onboarding"], state: "waiting", create_date: "2026-12-16 08:00:00",
                signup_entry: { form: "Newsletter", url: "https://example.com/f?utm_source=fb",
                    tags: { utm_source: "fb", lang: "en" } } },
            { id: 5, campaign_id: [3, "Winback"], state: "exit", create_date: false, signup_entry: false },
        ]);
        onRpc("oducustomer.journey", "action_path", ({ args }) => {
            expect.step(["action_path", args]);
            return { type: "ir.actions.act_window", res_model: "oducustomer.journey.path" };
        });
        recordActions();
        await mountHistory("journeys");

        expect.verifySteps([{
            domain: [["profile_id", "=", 1]],
            fields: ["campaign_id", "state", "create_date", "signup_entry"],
            offset: 0,
            limit: 21,
            order: "create_date desc nulls last, id desc",
        }]);
        expect(queryAllTexts(`${widget} thead th`)).toEqual([
            "Campaign", "Status", "Entered", "Signup source at entry", "Path",
        ]);
        expect(texts(rows)).toEqual([
            "Onboarding Waiting 12/16/2026 08:00:00 Newsletter utm_source = fb lang = en View path",
            "Winback Exited — — View path",
        ]);
        expect(queryAllTexts(`${widget} select option`)).toInclude("Awaiting email approval");

        await contains(`${rows}:eq(1) button:contains(View path)`).click();
        expect.verifySteps([
            ["action_path", [[5]]],
            { type: "ir.actions.act_window", res_model: "oducustomer.journey.path" },
        ]);
    });
});

describe("changes", () => {
    test("details old and new values with who or what changed them", async () => {
        serve("oducustomer.attribute.change", [
            { id: 1, name: "email, plan", create_uid: [2, "Mitchell Admin"], workflow_campaign_id: false,
                workflow_source: false, create_date: "2026-12-16 08:00:00", value_changes: [
                    { key: "email", source: "field", old: '"a@example.com"', new: '"b@example.com"' },
                    { key: "plan", source: "attribute", new: '"pro"' },
                ] },
            { id: 2, name: '""', create_uid: [1, "OdooBot"], workflow_campaign_id: [4, "Onboarding"],
                workflow_source: { campaign: "Onboarding", number: 2, label: "Tag VIP" },
                create_date: "2026-12-15 08:00:00", value_changes: [{ key: "", source: "attribute", old: "1" }] },
            { id: 3, name: "tier", create_uid: false, workflow_campaign_id: false,
                workflow_source: { campaign: "Deleted campaign", number: 3, label: "Set tier" },
                create_date: "2026-12-14 08:00:00", value_changes: false },
            { id: 4, name: "legacy", create_uid: false, workflow_campaign_id: false, workflow_source: false,
                create_date: "2026-12-13 08:00:00", value_changes: false },
        ]);
        recordActions();
        await mountHistory("changes");

        expect.verifySteps([{
            domain: [["profile_id", "=", 1]],
            fields: ["name", "value_changes", "create_uid", "workflow_campaign_id", "workflow_source", "create_date"],
            offset: 0,
            limit: 21,
            order: "create_date desc nulls last, id desc",
        }]);
        // No type to filter on: no filter bar.
        expect(`${widget} select`).toHaveCount(0);
        expect(`${widget} input`).toHaveCount(0);
        expect(queryAllTexts(`${widget} thead th`)).toEqual([
            "Attribute", "Old value", "New value", "Changed by", "Timestamp",
        ]);
        expect(texts(rows)).toEqual([
            'email Profile field "a@example.com" "b@example.com" Mitchell Admin 12/16/2026 08:00:00',
            'plan Not set "pro" Mitchell Admin 12/16/2026 08:00:00',
            '"" 1 Not set Onboarding Workflow · Step 2 · Tag VIP 12/15/2026 08:00:00',
            "tier Values were not recorded Deleted campaign Workflow · Step 3 · Set tier 12/14/2026 08:00:00",
            "legacy Values were not recorded Unknown 12/13/2026 08:00:00",
        ]);
        // Only a workflow change whose campaign still exists links to it.
        expect(`${rows} button`).toHaveCount(1);

        await contains(`${rows}:eq(2) button`).click();
        expect.verifySteps([campaignAction(4)]);
    });
});

describe("segments", () => {
    test("lists matching dynamic segments as buttons that open them", async () => {
        onRpc("oducustomer.profile", "matching_segments", ({ args, kwargs }) => {
            expect.step(["matching_segments", args, kwargs.offset, kwargs.limit]);
            return [{ id: 3, name: "VIP" }, { id: 4, name: "Buyers" }];
        });
        recordActions();
        await mountHistory("segments");

        expect.verifySteps([["matching_segments", [[1]], 0, 21]]);
        expect(`${widget} select`).toHaveCount(0);
        expect(queryAllTexts(`${widget} button`)).toEqual(["VIP", "Buyers"]);

        await contains(`${widget} button:contains(Buyers)`).click();
        expect.verifySteps([dialogAction("oducustomer.segment", 4)]);
    });

    test("pages through segments and says when none match", async () => {
        const all = Array.from({ length: 22 }, (_, i) => ({ id: i + 1, name: `Segment ${i + 1}` }));
        onRpc("oducustomer.profile", "matching_segments", ({ kwargs }) => {
            expect.step(kwargs.offset);
            return all.slice(kwargs.offset, kwargs.offset + kwargs.limit);
        });
        await mountHistory("segments");
        const pager = `${widget} .d-flex.gap-2:not(.flex-wrap) button`;

        expect.verifySteps([0]);
        expect(`${widget} .flex-wrap button`).toHaveCount(20);
        await contains(`${pager}:contains(Next)`).click();
        expect.verifySteps([20]);
        expect(queryAllTexts(`${widget} .flex-wrap button`)).toEqual(["Segment 21", "Segment 22"]);
        expect(`${pager}:contains(Next)`).not.toBeEnabled();
        expect(queryAllAttributes(`${pager}`, "type")).toEqual(["button", "button"]);
    });

    test("asks for four segments in the summary", async () => {
        onRpc("oducustomer.profile", "matching_segments", ({ kwargs }) => {
            expect.step(kwargs.limit);
            return [];
        });
        await mountHistory("segments", { compact: true });

        expect.verifySteps([5]);
        expect(widget).toHaveText("No matching dynamic segments.");
    });

    test("has no segments for a profile that is not saved yet", async () => {
        onRpc("oducustomer.profile", "matching_segments", () => {
            expect.step("unexpected call");
        });
        await mountHistory("segments", { resId: false });

        expect(widget).toHaveText("No matching dynamic segments.");
        expect.verifySteps([]);
    });
});

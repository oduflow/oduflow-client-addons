import { expect, test } from "@odoo/hoot";
import { click, queryAllTexts } from "@odoo/hoot-dom";
import { animationFrame, mockTimeZone } from "@odoo/hoot-mock";
import {
    defineModels,
    fields,
    mockService,
    models,
    mountView,
    onRpc,
} from "@web/../tests/web_test_helpers";

import {
    defineOducustomerModels,
    OducustomerProfile,
} from "@oducustomer/../tests/oducustomer_test_helpers";

// Models only this suite needs stay in the test file (the shared helper keeps the common ones).
class OducustomerCampaign extends models.Model {
    _name = "oducustomer.campaign";

    name = fields.Char();
}

class OducustomerExitContact extends models.Model {
    _name = "oducustomer.exit.contact";

    profile_id = fields.Many2one({ relation: "oducustomer.profile" });
    reason_names = fields.Char({ string: "Exit reasons" });
    exits = fields.Integer();

    _records = [
        { id: 1, profile_id: 1, reason_names: "Goal reached", exits: 1 },
        { id: 2, profile_id: 2, reason_names: "Goal reached, Unsubscribed", exits: 2 },
    ];
}

defineOducustomerModels();
defineModels([OducustomerCampaign, OducustomerExitContact]);

const arch = /* xml */ `
    <list js_class="oducustomer_exit_contacts" create="0" edit="0" delete="0">
        <field name="profile_id"/><field name="reason_names"/><field name="exits"/>
    </list>`;

const summarySection = ".o_oc_exit_summary";

function reasons() {
    return [
        { key: "goal", label: "Goal reached", count: 2 },
        { key: "unsubscribed", label: "Unsubscribed", count: 1 },
    ];
}

async function mountExitContacts(exit_summary) {
    mockTimeZone(0);
    OducustomerProfile._records = [
        { id: 1, email: "ada@example.com" },
        { id: 2, email: "grace@example.com" },
    ];
    await mountView({
        type: "list",
        resModel: "oducustomer.exit.contact",
        arch,
        context: exit_summary ? { exit_summary } : {},
    });
}

test("is a plain contact list when opened without an exit summary", async () => {
    await mountExitContacts(null);

    expect(".o_data_row").toHaveCount(2);
    expect(summarySection).toHaveCount(0);
});

test("summarizes contacts by exit reason with the refresh time", async () => {
    await mountExitContacts({
        campaign: 7,
        step: 2,
        total: 2,
        reasons: reasons(),
        updated: "2026-12-16 09:05:00",
    });

    expect(`${summarySection} h2`).toHaveText("Contacts by exit reason");
    expect(`${summarySection} small:first`).toHaveText("Updated 12/16/2026 09:05:00");
    expect(`${summarySection} span.px-2`).toHaveText("All contacts 2");
    expect(queryAllTexts(`${summarySection} button`)).toEqual(["Goal reached 2", "Unsubscribed 1"]);
    expect(`${summarySection} button[data-reason='goal']`).toBeEnabled();
    // 2 + 1 reasons for 2 contacts: someone exited for two reasons
    expect(`${summarySection}`).toHaveText(/Some contacts exited for more than one reason\./);
    expect(".o_data_row").toHaveCount(2);
});

test("does not warn about multiple reasons when the counts add up to the total", async () => {
    await mountExitContacts({ campaign: 7, step: 2, total: 3, reasons: reasons() });

    expect(`${summarySection} small`).toHaveCount(0);
    expect(`${summarySection}`).not.toHaveText(/more than one reason/);
});

test("explains that the breakdown is pending before the next workflow update", async () => {
    await mountExitContacts({ campaign: 7, step: 2, total: 2, reasons: null });

    expect(`${summarySection} button`).toHaveCount(0);
    expect(`${summarySection} small`).toHaveText("Preparing breakdown for the next workflow update.");
});

test("opens the journeys of the clicked exit reason through the campaign", async () => {
    const journeys = {
        type: "ir.actions.act_window",
        name: "Step 2 · Unsubscribed",
        res_model: "oducustomer.journey",
        views: [[false, "list"]],
    };
    onRpc("oducustomer.campaign", "action_exit_journeys", ({ args }) => {
        expect.step(["action_exit_journeys", ...args]);
        return journeys;
    });
    mockService("action", {
        doAction(action) {
            expect.step(["doAction", action]);
        },
    });
    await mountExitContacts({ campaign: 7, step: 2, total: 2, reasons: reasons() });

    await click(`${summarySection} button[data-reason='unsubscribed']`);
    await animationFrame();

    expect.verifySteps([
        ["action_exit_journeys", [7], 2, "unsubscribed"],
        ["doAction", journeys],
    ]);
});

test("disables the reason buttons when the campaign step is unknown", async () => {
    onRpc("oducustomer.campaign", "action_exit_journeys", () => {
        expect.step("unexpected call");
    });
    await mountExitContacts({ campaign: 7, step: 0, total: 2, reasons: reasons() });

    expect(`${summarySection} button`).toHaveCount(2);
    expect(`${summarySection} button[data-reason='goal']`).not.toBeEnabled();
    expect(`${summarySection} button[data-reason='unsubscribed']`).not.toBeEnabled();
    expect.verifySteps([]);
});

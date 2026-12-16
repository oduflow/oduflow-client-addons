import { mailModels } from "@mail/../tests/mail_test_helpers";
import { describe, expect, test } from "@odoo/hoot";
import { press, queryAllTexts, queryAllValues, queryOne } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import {
    contains,
    defineModels,
    fields,
    getService,
    makeServerError,
    models,
    mountWithCleanup,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import { downloadFile } from "@web/core/network/download";
import { WebClient } from "@web/webclient/webclient";

class OducustomerSavedReport extends models.Model {
    _name = "oducustomer.saved.report";

    name = fields.Char();
    start = fields.Date();
    end = fields.Date();
}

class OducustomerDelivery extends models.Model {
    _name = "oducustomer.delivery";

    subject = fields.Char();

    _records = [{ id: 1, subject: "Welcome!" }];
    _views = {
        list: `<list><field name="subject"/></list>`,
        form: `<form><field name="subject"/></form>`,
        search: `<search/>`,
    };
}

defineModels({ ...mailModels, OducustomerSavedReport, OducustomerDelivery });

const DEFAULT_START = "2026-11-17";
const DEFAULT_END = "2026-12-16";

function spring() {
    return { id: 2, name: "Spring sale", accepted: 200, opened: 50, clicked: 10 };
}

function onboarding() {
    return { id: 3, name: "Onboarding", accepted: 3, opened: 0, clicked: 0 };
}

/**
 * Serves the performance report: the server answers the default period for empty dates
 * and sums the campaign rows into the totals.
 */
function serveReport(campaigns = [spring(), onboarding()]) {
    onRpc("oducustomer.delivery", "performance", ({ kwargs }) => {
        expect.step(["performance", kwargs.start, kwargs.end]);
        const totals = { accepted: 0, opened: 0, clicked: 0 };
        for (const row of campaigns) {
            for (const metric of Object.keys(totals)) {
                totals[metric] += row[metric];
            }
        }
        return {
            start: kwargs.start || DEFAULT_START,
            end: kwargs.end || DEFAULT_END,
            totals,
            campaigns,
        };
    });
}

async function openReport(action = {}, { mount = true } = {}) {
    if (mount) {
        await mountWithCleanup(WebClient);
    }
    await getService("action").doAction({
        type: "ir.actions.client",
        tag: "oducustomer.performance",
        name: "Email performance",
        ...action,
    });
}

/** Changes a field the way a browser does for a native control: new value, then the event. */
async function setValue(selector, value, type = "change") {
    const element = queryOne(selector);
    element.value = value;
    element.dispatchEvent(new Event(type, { bubbles: true }));
    await animationFrame();
}

const presetSelect = "#oducustomer-preset";
const startInput = ".o_action form:eq(0) input[type=date]:eq(0)";
const endInput = ".o_action form:eq(0) input[type=date]:eq(1)";
const button = (text) => `.o_action button:contains(${text})`;
const campaignRows = ".o_action .card:eq(0) tbody tr";

describe("report", () => {
    test("shows the default period's campaign figures and totals", async () => {
        serveReport();
        onRpc("oducustomer.saved.report", "search_read", ({ kwargs }) => {
            expect.step(["saved reports", kwargs.fields]);
        });
        await openReport();

        expect.verifySteps([
            ["performance", null, null],
            ["saved reports", ["name", "start", "end"]],
        ]);
        expect(queryOne(startInput).value).toBe(DEFAULT_START);
        expect(queryOne(endInput).value).toBe(DEFAULT_END);
        expect(startInput).toHaveAttribute("max", DEFAULT_END);
        expect(endInput).toHaveAttribute("min", DEFAULT_START);
        expect(queryAllTexts(`${presetSelect} option`)).toEqual(["Custom period"]);
        expect(button("Delete saved report")).toHaveCount(0);
        expect(queryAllTexts(".o_action .card:eq(0) thead th")).toEqual([
            "Campaign", "Accepted", "Opened", "Clicked", "Open rate", "Click rate",
        ]);
        expect(queryAllTexts(campaignRows, { inline: true })).toEqual([
            "Spring sale 200 50 10 25.0% 5.0%",
            "Onboarding 3 0 0 0.0% 0.0%",
        ]);
        expect(".o_action tfoot tr").toHaveText("All campaigns 203 50 10 24.6% 4.9%", { inline: true });
        expect(`${campaignRows}:eq(0) button:eq(1)`).toHaveAttribute("aria-label", "opened · Spring sale");
        expect(".o_action tfoot button:eq(2)").toHaveAttribute("aria-label", "clicked · All campaigns");
        expect(button("Apply dates")).toBeEnabled();
        expect(button("Save period")).toBeEnabled();
        expect(button("Export CSV")).toBeEnabled();
        expect("#oc-conversion-campaign").toHaveValue("0");
        expect(queryAllTexts("#oc-conversion-campaign option")).toEqual([
            "Select a campaign", "Spring sale", "Onboarding",
        ]);
    });

    test("explains an empty period and offers nothing to export or compare", async () => {
        serveReport([]);
        await openReport();

        expect.verifySteps([["performance", null, null]]);
        expect(".o_action .card:eq(0) table").toHaveCount(0);
        expect(".o_action .card:eq(0) .card-body > p:last").toHaveText("No SMTP-accepted emails in this period.");
        expect("#oc-conversion-campaign").toHaveCount(0);
        expect(button("Export CSV")).not.toBeEnabled();
    });

    test("applies a custom period and waits for it before saving it", async () => {
        serveReport();
        await openReport();
        expect.verifySteps([["performance", null, null]]);

        await setValue(startInput, "2026-10-01", "input");
        expect(endInput).toHaveAttribute("min", "2026-10-01");
        // The figures on screen are still for the old period.
        expect(button("Save period")).not.toBeEnabled();

        await setValue(endInput, "2026-10-31", "input");
        expect(startInput).toHaveAttribute("max", "2026-10-31");
        await contains(button("Apply dates")).click();
        expect.verifySteps([["performance", "2026-10-01", "2026-10-31"]]);
        expect(button("Save period")).toBeEnabled();
        expect(presetSelect).toHaveValue("0");
    });

    test("disables the period controls while the report loads", async () => {
        const pending = Promise.withResolvers();
        let first = true;
        onRpc("oducustomer.delivery", "performance", ({ kwargs }) => {
            const report = { start: kwargs.start || DEFAULT_START, end: kwargs.end || DEFAULT_END,
                totals: spring(), campaigns: [spring()] };
            if (first) {
                first = false;
                return report;
            }
            return pending.promise.then(() => report);
        });
        await openReport();

        await contains(button("Apply dates")).click();
        expect(button("Apply dates")).not.toBeEnabled();
        expect(button("Save period")).not.toBeEnabled();
        expect(button("Export CSV")).not.toBeEnabled();
        expect(presetSelect).not.toBeEnabled();
        expect("#oc-conversion-campaign").not.toBeEnabled();

        pending.resolve();
        await animationFrame();
        expect(button("Apply dates")).toBeEnabled();
        expect(presetSelect).toBeEnabled();
    });

    test("opens the deliveries behind a figure and comes back to the same period", async () => {
        serveReport();
        OducustomerSavedReport._records = [{ id: 1, name: "November", start: "2026-11-01", end: "2026-11-30" }];
        onRpc("oducustomer.delivery", "performance_deliveries", ({ kwargs }) => {
            const { start, end, metric, campaign_id } = kwargs;
            expect.step(["deliveries", start, end, metric, campaign_id]);
            return {
                type: "ir.actions.act_window",
                name: "Opened emails",
                res_model: "oducustomer.delivery",
                views: [[false, "list"], [false, "form"]],
                domain: [],
            };
        });
        await openReport();
        await setValue(presetSelect, "1");
        expect.verifySteps([["performance", null, null], ["performance", "2026-11-01", "2026-11-30"]]);

        await contains(`${campaignRows}:eq(0) button:eq(1)`).click();
        expect.verifySteps([["deliveries", "2026-11-01", "2026-11-30", "opened", 2]]);
        expect(".o_list_view .o_data_row").toHaveCount(1);

        await contains(".o_back_button").click();
        expect.verifySteps([["performance", "2026-11-01", "2026-11-30"]]);
        expect(presetSelect).toHaveValue("1");
        expect(queryOne(startInput).value).toBe("2026-11-01");

        // The totals row asks for every campaign.
        await contains(".o_action tfoot button:eq(0)").click();
        expect.verifySteps([["deliveries", "2026-11-01", "2026-11-30", "accepted", null]]);
    });

    test("restores a remembered period and keeps its saved report only while it matches", async () => {
        serveReport();
        OducustomerSavedReport._records = [
            { id: 1, name: "November", start: "2026-11-01", end: "2026-11-30" },
            { id: 2, name: "October", start: "2026-10-01", end: "2026-10-30" },
        ];
        await openReport({ globalState: { start: "2026-11-01", end: "2026-11-30", selected: 1 } });
        expect.verifySteps([["performance", "2026-11-01", "2026-11-30"]]);
        expect(presetSelect).toHaveValue("1");
        expect(button("Delete saved report")).toHaveCount(1);

        // The saved October report was edited since: its period no longer matches.
        await openReport(
            { globalState: { start: "2026-10-01", end: "2026-10-31", selected: 2 } },
            { mount: false }
        );
        expect.verifySteps([["performance", "2026-10-01", "2026-10-31"]]);
        expect(presetSelect).toHaveValue("0");
        expect(button("Delete saved report")).toHaveCount(0);
    });
});

describe("saved reports", () => {
    test("names and saves the applied period, then selects it", async () => {
        serveReport();
        const created = Promise.withResolvers();
        onRpc("oducustomer.saved.report", "create", async ({ args }) => {
            expect.step(["create", args[0]]);
            await created.promise;
        });
        await openReport();
        expect.verifySteps([["performance", null, null]]);

        await contains(button("Save period")).click();
        expect(button("Save period")).toHaveCount(0);
        const name = ".o_action form:eq(1) input";
        expect(name).toHaveValue("");
        expect(button("Save report")).not.toBeEnabled();
        await setValue(name, "   ", "input");
        expect(button("Save report")).not.toBeEnabled();
        await setValue(name, "  Last 30 days ", "input");
        expect(button("Save report")).toBeEnabled();

        // Submitting twice (e.g. Enter pressed again) creates a single report.
        const form = queryOne(".o_action form:eq(1)");
        form.dispatchEvent(new SubmitEvent("submit", { bubbles: true, cancelable: true }));
        form.dispatchEvent(new SubmitEvent("submit", { bubbles: true, cancelable: true }));
        await animationFrame();
        expect.verifySteps([["create", [{ name: "Last 30 days", start: DEFAULT_START, end: DEFAULT_END }]]]);
        expect(button("Save report")).not.toBeEnabled();
        expect(button("Cancel")).not.toBeEnabled();
        expect(presetSelect).not.toBeEnabled();

        created.resolve();
        await animationFrame();
        await animationFrame();
        expect(".o_action form").toHaveCount(1);
        expect(queryAllTexts(`${presetSelect} option`)).toEqual(["Custom period", "Last 30 days"]);
        expect(presetSelect).toHaveValue(queryAllValues(`${presetSelect} option`)[1]);
        expect(button("Delete saved report")).toBeEnabled();
        expect(button("Save period")).toBeEnabled();
    });

    test("cancels naming a period", async () => {
        serveReport();
        onRpc("oducustomer.saved.report", "create", () => expect.step("create"));
        await openReport();

        await contains(button("Save period")).click();
        await setValue(".o_action form:eq(1) input", "Draft", "input");
        await contains(button("Cancel")).click();
        expect(".o_action form").toHaveCount(1);

        // Naming starts from an empty name again.
        await contains(button("Save period")).click();
        expect(".o_action form:eq(1) input").toHaveValue("");
        expect.verifySteps([["performance", null, null]]);
    });

    test("switches between saved reports and back to a custom period", async () => {
        serveReport();
        OducustomerSavedReport._records = [
            { id: 1, name: "November", start: "2026-11-01", end: "2026-11-30" },
            { id: 2, name: "October", start: "2026-10-01", end: "2026-10-31" },
        ];
        await openReport();
        expect(queryAllTexts(`${presetSelect} option`)).toEqual(["Custom period", "November", "October"]);

        await setValue(presetSelect, "2");
        expect(queryOne(startInput).value).toBe("2026-10-01");
        expect(queryOne(endInput).value).toBe("2026-10-31");
        await contains(button("Save period")).click();
        await setValue(presetSelect, "1");
        // Choosing a report closes the naming form.
        expect(".o_action form").toHaveCount(1);
        expect(presetSelect).toHaveValue("1");

        // "Custom period" keeps the figures and only forgets the saved report.
        await setValue(presetSelect, "0");
        expect(presetSelect).toHaveValue("0");
        expect(queryOne(startInput).value).toBe("2026-11-01");
        expect(button("Delete saved report")).toHaveCount(0);
        expect.verifySteps([
            ["performance", null, null],
            ["performance", "2026-10-01", "2026-10-31"],
            ["performance", "2026-11-01", "2026-11-30"],
        ]);
    });

    test("deletes the selected saved report after confirmation", async () => {
        serveReport();
        OducustomerSavedReport._records = [{ id: 1, name: "November", start: "2026-11-01", end: "2026-11-30" }];
        onRpc("oducustomer.saved.report", "unlink", ({ args }) => {
            expect.step(["unlink", args[0]]);
        });
        await openReport();
        await setValue(presetSelect, "1");

        await contains(button("Delete saved report")).click();
        expect(".modal-title").toHaveText("Delete saved report");
        expect(".modal-body").toHaveText('Delete "November" from your saved reports?');
        expect(".modal-footer button").toHaveCount(1); // no cancel button: closing the dialog cancels
        await press("Escape");
        await animationFrame();
        expect(".modal").toHaveCount(0);
        expect(presetSelect).toHaveValue("1");

        await contains(button("Delete saved report")).click();
        await contains(".modal-footer .btn-danger").click();
        expect.verifySteps([
            ["performance", null, null],
            ["performance", "2026-11-01", "2026-11-30"],
            ["unlink", [1]],
        ]);
        expect(queryAllTexts(`${presetSelect} option`)).toEqual(["Custom period"]);
        expect(presetSelect).toHaveValue("0");
        expect(button("Delete saved report")).toHaveCount(0);
        // The figures stay on the deleted report's period.
        expect(queryOne(startInput).value).toBe("2026-11-01");
    });
});

describe("conversion by email", () => {
    const emails = [
        { position: 1, name: "Welcome", event: "purchase", recipients: 120, converted: 12 },
        { position: 3, name: "Reminder", event: false, recipients: 80, converted: 0 },
        { position: 4, name: "Last call", event: "purchase", recipients: 0, converted: 0 },
    ];

    test("compares the email steps of the chosen campaign", async () => {
        serveReport();
        const pending = Promise.withResolvers();
        onRpc("oducustomer.delivery", "email_step_performance", async ({ kwargs }) => {
            const { start, end, campaign_id } = kwargs;
            expect.step(["email steps", start, end, campaign_id]);
            await pending.promise;
            return campaign_id === 2 ? emails : [];
        });
        await openReport();
        expect.verifySteps([["performance", null, null]]);

        await setValue("#oc-conversion-campaign", "2");
        expect.verifySteps([["email steps", DEFAULT_START, DEFAULT_END, 2]]);
        expect(".o_action [role=status]").toHaveText("Loading email results…");

        pending.resolve();
        await animationFrame();
        expect(".o_action section table").toHaveAttribute("aria-labelledby", "oc-conversion-heading");
        expect(queryAllTexts(".o_action section thead th")).toEqual([
            "Email step", "Conversion event", "Unique recipients", "Converted", "Conversion rate",
        ]);
        expect(queryAllTexts(".o_action section tbody tr", { inline: true })).toEqual([
            "1 · Welcome purchase 120 12 10.0%",
            "3 · Reminder — 80 — —",
            "4 · Last call purchase 0 0 —",
        ]);

        await setValue("#oc-conversion-campaign", "3");
        expect.verifySteps([["email steps", DEFAULT_START, DEFAULT_END, 3]]);
        await animationFrame();
        expect(".o_action section p").toHaveText("No published email steps.");

        await setValue("#oc-conversion-campaign", "0");
        expect.verifySteps([]);
        expect(".o_action section p").toHaveCount(0);
        expect(".o_action section table").toHaveCount(0);
    });

    test("shows only the latest campaign when answers arrive out of order", async () => {
        serveReport();
        const slow = Promise.withResolvers();
        onRpc("oducustomer.delivery", "email_step_performance", ({ kwargs }) => {
            expect.step(kwargs.campaign_id);
            return kwargs.campaign_id === 2 ? slow.promise : [];
        });
        await openReport();
        expect.verifySteps([["performance", null, null]]);

        await setValue("#oc-conversion-campaign", "2");
        await setValue("#oc-conversion-campaign", "3");
        expect(".o_action section p").toHaveText("No published email steps.");

        slow.resolve(emails);
        await animationFrame();
        expect.verifySteps([2, 3]);
        expect("#oc-conversion-campaign").toHaveValue("3");
        expect(".o_action section p").toHaveText("No published email steps.");
        expect(".o_action section table").toHaveCount(0);
    });

    test("forgets the compared campaign when the period changes", async () => {
        serveReport();
        onRpc("oducustomer.delivery", "email_step_performance", () => emails);
        await openReport();
        await setValue("#oc-conversion-campaign", "2");
        expect(".o_action section tbody tr").toHaveCount(3);

        await contains(button("Apply dates")).click();
        expect("#oc-conversion-campaign").toHaveValue("0");
        expect(".o_action section table").toHaveCount(0);
        expect.verifySteps([["performance", null, null], ["performance", DEFAULT_START, DEFAULT_END]]);
    });

    test("resets the campaign choice when its results cannot be loaded", async () => {
        expect.errors(1);
        serveReport();
        onRpc("oducustomer.delivery", "email_step_performance", () => {
            throw makeServerError({ message: "Select a campaign" });
        });
        await openReport();
        expect.verifySteps([["performance", null, null]]);

        await setValue("#oc-conversion-campaign", "2");
        await animationFrame();
        expect("#oc-conversion-campaign").toHaveValue("0");
        expect(".o_action [role=status]").toHaveCount(0);
        expect.verifyErrors([/Select a campaign/]);
    });

    test("keeps the newer choice when an older request fails", async () => {
        expect.errors(1);
        serveReport();
        const slow = Promise.withResolvers();
        onRpc("oducustomer.delivery", "email_step_performance", ({ kwargs }) =>
            kwargs.campaign_id === 2 ? slow.promise : emails
        );
        await openReport();
        expect.verifySteps([["performance", null, null]]);

        await setValue("#oc-conversion-campaign", "2");
        await setValue("#oc-conversion-campaign", "3");
        slow.reject(makeServerError({ message: "Campaign deleted" }));
        await animationFrame();
        await animationFrame();
        expect("#oc-conversion-campaign").toHaveValue("3");
        expect(".o_action section tbody tr").toHaveCount(3);
        expect.verifyErrors([/Campaign deleted/]);
    });
});

describe("export", () => {
    test("downloads the figures as a spreadsheet-safe CSV", async () => {
        serveReport([
            spring(),
            { id: 4, name: "=SUM(A1)", accepted: 4, opened: 1, clicked: 0 },
            { id: 5, name: ' +1 "best" offer', accepted: 2, opened: 0, clicked: 0 },
            { id: 6, name: "\tTabbed", accepted: 1, opened: 1, clicked: 1 },
            { id: 7, name: "Re-engage", accepted: 1, opened: 0, clicked: 0 },
        ]);
        patchWithCleanup(downloadFile, {
            _download(data, filename, mimetype) {
                expect.step([data, filename, mimetype]);
            },
        });
        await openReport();
        expect.verifySteps([["performance", null, null]]);

        await contains(button("Export CSV")).click();
        const lines = [
            '"Campaign ID","Campaign","Accepted","Opened","Clicked","Open rate","Click rate"',
            '"2","Spring sale","200","50","10","25.0%","5.0%"',
            '"4","\'=SUM(A1)","4","1","0","25.0%","0.0%"',
            '"5","\' +1 ""best"" offer","2","0","0","0.0%","0.0%"',
            '"6","\'\tTabbed","1","1","1","100.0%","100.0%"',
            '"7","Re-engage","1","0","0","0.0%","0.0%"',
            '"","All campaigns","208","52","11","25.0%","5.3%"',
        ];
        expect.verifySteps([[
            "﻿" + lines.join("\r\n") + "\r\n",
            `email-performance-${DEFAULT_START}-${DEFAULT_END}.csv`,
            "text/csv;charset=utf-8",
        ]]);
    });
});

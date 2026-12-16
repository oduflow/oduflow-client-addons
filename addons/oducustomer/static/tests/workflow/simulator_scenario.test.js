import { describe, expect, test } from "@odoo/hoot";
import { click, edit, queryAll, select } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { makeServerError, onRpc } from "@web/../tests/web_test_helpers";

import {
    CAMPAIGN_ID,
    chooseContact,
    defineSimulatorModels,
    deferred,
    finishedResult,
    mockSimulate,
    openSimulator,
    runButton,
    setStart,
    setValue,
    texts,
    workflowGraph,
} from "./simulator_test_helpers";

defineSimulatorModels();

const panel = ".o_oc_sim_panel";
const alert = `${panel} .alert-danger`;
const eventsDetails = `${panel} details:has(summary:contains(Simulated events))`;
const emailsDetails = `${panel} details:has(summary:contains(Email outcomes))`;
const mailBlock = (index) => `${emailsDetails} .o_oc_sim_block:eq(${index})`;
const eventBlock = (index) => `${eventsDetails} .o_oc_sim_block:eq(${index})`;
const LINKS = { 11: ["https://shop.example/a", "https://shop.example/b"], 13: [] };

async function type(selector, value) {
    await click(selector);
    await edit(value, { confirm: false });
    await animationFrame();
}

async function openDetails(selector) {
    await click(`${selector} > summary`);
    await animationFrame();
}

async function setOutcome(index, value) {
    await select(value, { target: `${mailBlock(index)} select` });
    await animationFrame();
}

async function addEvent({ name, minutes, payload }) {
    await click(`${eventsDetails} button:contains(Add event)`);
    await animationFrame();
    const index = queryAll(`${eventsDetails} .o_oc_sim_block`).length - 1;
    if (name !== undefined) {
        await type(`${eventBlock(index)} input[type=text]`, name);
    }
    if (minutes !== undefined) {
        await setValue(`${eventBlock(index)} input[type=number]`, minutes);
    }
    if (payload !== undefined) {
        await type(`${eventBlock(index)} textarea`, payload);
    }
}

function mockLinks(answer = LINKS) {
    onRpc("oducustomer.campaign", "workflow_simulation_links", ({ args }) => {
        expect.step(["workflow_simulation_links", args]);
        return typeof answer === "function" ? answer() : answer;
    });
}

async function openWithContact(graph) {
    await openSimulator(graph ? { graph } : undefined);
    await chooseContact("ada");
}

async function runExpectingError(message) {
    await click(runButton);
    await animationFrame();
    expect(alert).toHaveText(message);
    // Invalid input never reaches the server.
    expect.verifySteps([]);
}

describe("trigger data", () => {
    for (const [trigger, label, example] of [
        ["event", "Trigger event data", '{"order_number": "SO001"}'],
        ["api", "Initial journey data", '{"amount": 125}'],
        ["form", "Signup source attributes", '{"campaign_source": "summer"}'],
        ["object", "Source record fields", '{"id": 12, "amount_total": 50}'],
    ]) {
        test(`${trigger} trigger asks for ${label}`, async () => {
            await openSimulator({ graph: workflowGraph({ trigger }) });
            expect(`label[for=oc-sim-trigger]`).toHaveText(`${label} · JSON`);
            expect("#oc-sim-trigger").toHaveAttribute("placeholder", example);
            expect(`${panel} small:contains(order_paid)`).toHaveCount(trigger === "event" ? 1 : 0);
        });
    }

    test("a segment trigger has no trigger data", async () => {
        await openSimulator({ graph: workflowGraph({ trigger: "segment", trigger_event: false }) });
        expect("#oc-sim-trigger").toHaveCount(0);
        expect("label[for=oc-sim-trigger]").toHaveCount(0);
    });
});

describe("scenario options", () => {
    test("sends every scenario input to the server", async () => {
        mockLinks();
        mockSimulate(finishedResult());
        await openWithContact();
        await setStart("2026-12-20T08:30");
        await type("#oc-sim-trigger", '{"order_number": "SO7"}');
        await openDetails(`${panel} details:has(summary:contains(Contact attributes))`);
        await type("#oc-sim-attributes", '{"plan": "pro"}');
        await openDetails(eventsDetails);
        await addEvent({ name: " purchase ", minutes: "45", payload: '{"amount": 70}' });
        await addEvent({ name: "refund", minutes: "0" });
        expect(texts(`${eventsDetails} summary`)).toEqual(["Simulated events 2"]);
        await openDetails(emailsDetails);
        await setOutcome(0, "click");
        expect.verifySteps([["workflow_simulation_links", [[CAMPAIGN_ID]]]]);
        await type(`${mailBlock(0)} input[type=number]`, "5");
        await type(`${mailBlock(0)} input[type=text]`, "  https://shop.example/offer  ");
        await setOutcome(1, "open");
        expect(`${mailBlock(1)} input[type=number]`).toHaveValue(0);
        expect(`${mailBlock(1)} input[type=text]`).toHaveCount(0);
        await type(`${mailBlock(1)} input[type=number]`, "15");

        await click(runButton);
        await animationFrame();
        expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, {
            start_at: "2026-12-20 08:30:00",
            attributes: { plan: "pro" },
            trigger: { order_number: "SO7" },
            events: [
                { name: "purchase", minutes: 45, payload: { amount: 70 } },
                { name: "refund", minutes: 0, payload: {} },
            ],
            emails: {
                11: { outcome: "click", minutes: 5, url: "https://shop.example/offer" },
                13: { outcome: "open", minutes: 15 },
            },
        }]]]);
        expect(".o_oc_sim_step").toHaveCount(3);
    });

    for (const outcome of ["skipped", "failed", "unknown"]) {
        test(`a ${outcome} email outcome has no delay`, async () => {
            mockSimulate(finishedResult());
            await openWithContact();
            await openDetails(emailsDetails);
            await setOutcome(1, outcome);
            expect(`${mailBlock(1)} input`).toHaveCount(0);
            await click(runButton);
            await animationFrame();
            expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, {
                start_at: "2026-12-16 10:00:00", attributes: {}, trigger: {}, events: [],
                emails: { 13: { outcome } },
            }]]]);
        });
    }

    test("a click without URL leaves the link choice to the server", async () => {
        mockLinks();
        mockSimulate(finishedResult());
        await openWithContact();
        await openDetails(emailsDetails);
        await setOutcome(1, "click");
        expect.verifySteps([["workflow_simulation_links", [[CAMPAIGN_ID]]]]);
        await type(`${mailBlock(1)} input[type=text]`, "   ");
        await click(runButton);
        await animationFrame();
        expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, {
            start_at: "2026-12-16 10:00:00", attributes: {}, trigger: {}, events: [],
            emails: { 13: { outcome: "click", minutes: 0 } },
        }]]]);
    });

    test("events can be added up to twenty and removed", async () => {
        await openWithContact();
        await openDetails(eventsDetails);
        await addEvent({ name: "first" });
        await addEvent({ name: "second" });
        expect(`${eventBlock(0)} input[type=number]`).toHaveValue(30);
        expect(`${eventBlock(0)} textarea`).toHaveAttribute("placeholder", '{"amount": 125}');
        await click(`${eventBlock(0)} button[aria-label="Remove event"]`);
        await animationFrame();
        expect(`${eventsDetails} .o_oc_sim_block`).toHaveCount(1);
        expect(`${eventBlock(0)} input[type=text]`).toHaveValue("second");

        for (let i = 0; i < 19; i++) {
            await click(`${eventsDetails} button:contains(Add event)`);
        }
        await animationFrame();
        expect(texts(`${eventsDetails} summary`)).toEqual(["Simulated events 20"]);
        expect(`${eventsDetails} button:contains(Add event)`).not.toBeEnabled();
    });
});

describe("scenario validation", () => {
    test("rejects an empty or malformed start time", async () => {
        mockSimulate(finishedResult());
        await openWithContact();
        await setStart("");
        await runExpectingError("Choose a valid local start time.");
        // A value the picker can hold but that is not minute-precise is refused too.
        await setStart("2026-12-17T09:15:30");
        await runExpectingError("Choose a valid local start time.");

        // Correcting the input clears the message on the next run.
        await setStart("2026-12-17T09:15");
        await click(runButton);
        await animationFrame();
        expect(alert).toHaveCount(0);
        expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, {
            start_at: "2026-12-17 09:15:00", attributes: {}, trigger: {}, events: [], emails: {},
        }]]]);
    });

    for (const [field, value, message] of [
        ["#oc-sim-trigger", "{order: 1}", "Enter a JSON object in Trigger event data."],
        ["#oc-sim-trigger", "null", "Enter a JSON object in Trigger event data."],
        ["#oc-sim-attributes", '["pro"]', "Enter a JSON object in Contact attributes."],
        ["#oc-sim-attributes", "42", "Enter a JSON object in Contact attributes."],
    ]) {
        test(`rejects ${value} in ${field}`, async () => {
            await openWithContact();
            await openDetails(`${panel} details:has(summary:contains(Contact attributes))`);
            await type(field, value);
            await runExpectingError(message);
        });
    }

    for (const [event, message] of [
        [{ name: "  " }, "Give each simulated event a name."],
        [{ name: "purchase", minutes: "" }, "Choose a delay between 0 and 525600 whole minutes."],
        [{ name: "purchase", minutes: "1.5" }, "Choose a delay between 0 and 525600 whole minutes."],
        [{ name: "purchase", minutes: "-1" }, "Choose a delay between 0 and 525600 whole minutes."],
        [{ name: "purchase", minutes: "525601" }, "Choose a delay between 0 and 525600 whole minutes."],
        [{ name: "purchase", payload: "[1]" }, "Enter a JSON object in purchase."],
    ]) {
        test(`rejects the event ${JSON.stringify(event)}`, async () => {
            await openWithContact();
            await openDetails(eventsDetails);
            await addEvent(event);
            await runExpectingError(message);
        });
    }

    test("rejects an invalid email delay", async () => {
        await openWithContact();
        await openDetails(emailsDetails);
        await setOutcome(0, "open");
        await setValue(`${mailBlock(0)} input[type=number]`, "");
        await runExpectingError("Choose a delay between 0 and 525600 whole minutes.");
    });
});

describe("clicked link suggestions", () => {
    test("are loaded once and offered per email", async () => {
        mockLinks();
        await openWithContact();
        await openDetails(emailsDetails);
        await setOutcome(0, "click");
        expect.verifySteps([["workflow_simulation_links", [[CAMPAIGN_ID]]]]);
        expect(`${mailBlock(0)} label:contains(Minutes after email)`).toHaveCount(1);
        expect(`${mailBlock(0)} input[type=text]`).toHaveAttribute("list", "oc-sim-urls-11");
        expect(`${mailBlock(0)} input[type=text]`).toHaveAttribute("placeholder", "First tracked link");
        expect(queryAll("#oc-sim-urls-11 option").map((o) => o.value)).toEqual(LINKS[11]);

        await setOutcome(1, "click");
        expect.verifySteps([]);
        expect("#oc-sim-urls-13 option").toHaveCount(0);

        // Back to "accepted": no delay and no URL.
        await setOutcome(0, "accepted");
        expect(`${mailBlock(0)} input`).toHaveCount(0);
        await setOutcome(0, "click");
        expect.verifySteps([]);
        expect("#oc-sim-urls-11 option").toHaveCount(2);
    });

    test("are requested only once while loading", async () => {
        const links = deferred();
        mockLinks(() => links);
        await openWithContact();
        await openDetails(emailsDetails);
        await setOutcome(0, "click");
        await setOutcome(1, "click");
        expect.verifySteps([["workflow_simulation_links", [[CAMPAIGN_ID]]]]);
        expect("#oc-sim-urls-11 option").toHaveCount(0);
        links.resolve(LINKS);
        await animationFrame();
        expect("#oc-sim-urls-11 option").toHaveCount(2);
    });

    test("are optional when they cannot be loaded", async () => {
        mockLinks(() => {
            throw makeServerError({ message: "Access denied" });
        });
        mockSimulate(finishedResult());
        await openWithContact();
        await openDetails(emailsDetails);
        await setOutcome(0, "click");
        expect.verifySteps([["workflow_simulation_links", [[CAMPAIGN_ID]]]]);
        expect("#oc-sim-urls-11 option").toHaveCount(0);
        expect(alert).toHaveCount(0);
        await type(`${mailBlock(0)} input[type=text]`, "https://shop.example/manual");
        await click(runButton);
        await animationFrame();
        expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, {
            start_at: "2026-12-16 10:00:00", attributes: {}, trigger: {}, events: [],
            emails: { 11: { outcome: "click", minutes: 0, url: "https://shop.example/manual" } },
        }]]]);
    });

    test("that arrive after leaving the simulator are dropped", async () => {
        const late = deferred();
        let calls = 0;
        mockLinks(() => (calls++ ? LINKS : late));
        await openWithContact();
        await openDetails(emailsDetails);
        await setOutcome(0, "click");
        expect.verifySteps([["workflow_simulation_links", [[CAMPAIGN_ID]]]]);
        await click(".o_oc_tools button:contains(Exit simulation)");
        await animationFrame();
        late.resolve({ 11: ["https://stale.example"] });
        await animationFrame();

        await click(".o_oc_tools .btn-primary:contains(Simulate)");
        await animationFrame();
        await openDetails(emailsDetails);
        expect(`${mailBlock(0)} select`).toHaveValue("accepted");
        await setOutcome(0, "click");
        // The stale answer was not kept, so suggestions are requested again.
        expect.verifySteps([["workflow_simulation_links", [[CAMPAIGN_ID]]]]);
        expect(queryAll("#oc-sim-urls-11 option").map((o) => o.value)).toEqual(LINKS[11]);
    });
});

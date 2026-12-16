import { describe, expect, test } from "@odoo/hoot";
import { click, press, queryFirst } from "@odoo/hoot-dom";
import { advanceTime, animationFrame } from "@odoo/hoot-mock";
import { makeServerError, onRpc } from "@web/../tests/web_test_helpers";

import { WorkflowSimulation } from "@oducustomer/workflow/simulator";
import {
    CAMPAIGN_ID,
    chooseContact,
    defineSimulatorModels,
    deferred,
    finishedResult,
    mockSimulate,
    openSimulator,
    runButton,
    searchContact,
    texts,
} from "./simulator_test_helpers";

defineSimulatorModels();

const panel = ".o_oc_sim_panel";
const listbox = "#oc-sim-people";
const counter = `${panel} header strong.text-nowrap`;
const playButton = `${panel} header .btn-group .btn-primary`;
const DEFAULT_OPTIONS = {
    start_at: "2026-12-16 10:00:00", attributes: {}, trigger: {}, events: [], emails: {},
};

function node(id) {
    return `.o_oc_node[data-id="${id}"]`;
}

async function runFinishedJourney(result = finishedResult()) {
    mockSimulate(result);
    await openSimulator();
    await chooseContact("ada");
    await click(runButton);
    await animationFrame();
    expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, DEFAULT_OPTIONS]]]);
}

describe("entering simulation", () => {
    test("shows a safe scenario form next to a compact canvas", async () => {
        await openSimulator();
        expect(".o_oc_designer").toHaveClass("o_oc_simulating");
        expect(".o_oc_tools h2").toHaveText("Workflow simulator");
        expect(".o_oc_safe_note").toHaveText("No emails or profile changes");
        expect(panel).toHaveCount(1);
        expect(`${panel} legend`).toHaveText("Scenario");
        expect("#oc-sim-contact").toHaveAttribute("placeholder", "Name, email or external ID");
        expect("#oc-sim-contact").toHaveAttribute("aria-expanded", "false");
        expect(queryFirst("#oc-sim-start").value).toBe("2026-12-16T10:00");
        expect(listbox).toHaveCount(0);
        expect(texts(`${panel} summary`)).toEqual([
            "Contact attributes", "Simulated events 0", "Email outcomes 2",
        ]);
        // One block per email step, labelled with its position and name.
        expect(".o_oc_sim_block").toHaveCount(2);
        const labels = texts(".o_oc_sim_block > label");
        expect(labels[0]).toMatch(/^1 · Welcome/);
        expect(labels[1]).toMatch(/^3 · Offer/);
        expect(texts(".o_oc_sim_block:eq(0) option")).toEqual([
            "SMTP accepted", "Opened", "Clicked", "Skipped", "Failed", "Unconfirmed",
        ]);
        expect(".o_oc_sim_block select:eq(0)").toHaveValue("accepted");
        expect(runButton).not.toBeEnabled();
        expect(`${panel} .alert-danger`).toHaveCount(0);
        // No route is highlighted before a run; editing controls are locked.
        expect(".o_oc_node.o_oc_route, .o_oc_node.o_oc_unused").toHaveCount(0);
        expect(`${node(11)} .o_oc_title`).not.toBeEnabled();
        expect(`${node(12)} .o_oc_ports button:eq(0)`).not.toBeEnabled();
    });

    test("exiting discards the scenario", async () => {
        await openSimulator();
        await chooseContact("ada");
        expect(`${panel} .o_oc_sim_person strong`).toHaveText("Ada Lovelace");
        await click(".o_oc_tools button:contains(Exit simulation)");
        await animationFrame();
        expect(panel).toHaveCount(0);
        expect(".o_oc_designer").not.toHaveClass("o_oc_simulating");
        expect(".o_oc_tools h2").toHaveText("Workflow designer");

        await click(".o_oc_tools .btn-primary:contains(Simulate)");
        await animationFrame();
        expect("input#oc-sim-contact").toHaveValue("");
        expect(runButton).not.toBeEnabled();
    });
});

describe("contact search", () => {
    test("lists the latest contacts after the debounce and fills the combobox", async () => {
        onRpc("oducustomer.profile", "search_read", ({ kwargs }) => {
            expect.step([kwargs.domain, kwargs.fields, kwargs.limit, kwargs.order]);
        });
        await openSimulator();
        await click("#oc-sim-contact");
        await animationFrame();
        expect("#oc-sim-contact").toHaveAttribute("aria-expanded", "true");
        expect(`${listbox} [role=status]`).toHaveText("Searching…");
        expect.verifySteps([]);

        await advanceTime(180);
        await animationFrame();
        expect.verifySteps([[[], ["name", "email", "external_id", "subscribed"], 8, "id desc"]]);
        expect(`${listbox} [role=status]`).toHaveCount(0);
        // Rows keep the server order; the label falls back from name to email to external ID.
        expect(texts(`${listbox} strong`)).toEqual(["Ada Lovelace", "grace@example.test", "C-3", "Alan Turing"]);
        expect(texts(`${listbox} small`)).toEqual(["ada@example.test · C-1", "C-2", "C-3", "C-4"]);
        expect(`${listbox} #oc-sim-person-0`).toHaveAttribute("aria-selected", "true");
        expect("#oc-sim-contact").toHaveAttribute("aria-activedescendant", "oc-sim-person-0");
    });

    test("searches name, email and external ID with the typed term", async () => {
        onRpc("oducustomer.profile", "search_read", ({ kwargs }) => {
            expect.step(kwargs.domain);
        });
        await openSimulator();
        await searchContact("  grace ");
        expect.verifySteps([
            ["|", "|", ["name", "ilike", "grace"], ["email", "ilike", "grace"], ["external_id", "ilike", "grace"]],
        ]);
        expect(texts(`${listbox} strong`)).toEqual(["grace@example.test"]);

        await searchContact("nobody");
        expect.verifySteps([
            ["|", "|", ["name", "ilike", "nobody"], ["email", "ilike", "nobody"], ["external_id", "ilike", "nobody"]],
        ]);
        expect(`${listbox} [role=status]`).toHaveText("No contacts found");
        expect("#oc-sim-contact").not.toHaveAttribute("aria-activedescendant");
        // Enter without a match keeps the combobox as it is.
        await press("Enter");
        await animationFrame();
        expect("input#oc-sim-contact").toHaveCount(1);
        expect(runButton).not.toBeEnabled();
    });

    test("is driven by the keyboard", async () => {
        await openSimulator();
        await searchContact("");
        await press("ArrowDown");
        await animationFrame();
        expect("#oc-sim-person-1").toHaveAttribute("aria-selected", "true");
        expect("#oc-sim-person-0").toHaveAttribute("aria-selected", "false");
        expect("#oc-sim-contact").toHaveAttribute("aria-activedescendant", "oc-sim-person-1");
        await press("ArrowUp");
        await press("ArrowUp");
        await animationFrame();
        // Wraps around to the last contact.
        expect("#oc-sim-person-3").toHaveAttribute("aria-selected", "true");

        // Other keys are left to the input.
        await press("Shift");
        await animationFrame();
        expect("#oc-sim-person-3").toHaveAttribute("aria-selected", "true");

        await press("Escape");
        await animationFrame();
        expect(listbox).toHaveCount(0);
        expect("#oc-sim-contact").toHaveAttribute("aria-expanded", "false");

        // Arrow keys reopen a closed list with a fresh search.
        await press("ArrowDown");
        await animationFrame();
        expect(`${listbox} [role=status]`).toHaveText("Searching…");
        // Arrow keys do nothing while the search is pending.
        await press("ArrowDown");
        await animationFrame();
        expect(`${listbox} [role=status]`).toHaveText("Searching…");
        await advanceTime(180);
        await animationFrame();
        expect("#oc-sim-person-0").toHaveAttribute("aria-selected", "true");
        await press("Enter");
        await animationFrame();

        expect(listbox).toHaveCount(0);
        expect(`${panel} .o_oc_sim_person strong`).toHaveText("Ada Lovelace");
        expect(`${panel} .o_oc_sim_person small`).toHaveText("ada@example.test · C-1");
        expect(`${panel} .o_oc_sim_person .text-warning`).toHaveCount(0);
        expect(runButton).toBeEnabled();
    });

    test("a chosen contact without consent is flagged and can be changed", async () => {
        await openSimulator();
        await chooseContact("", 3);
        expect(`${panel} .o_oc_sim_person strong`).toHaveText("Alan Turing");
        expect(texts(`${panel} .o_oc_sim_person small`)).toEqual(["C-4", "No email consent"]);
        expect(runButton).toBeEnabled();

        await click("button#oc-sim-contact");
        await animationFrame();
        expect("button#oc-sim-contact").toHaveCount(0);
        expect("input#oc-sim-contact").toHaveValue("");
        expect(runButton).not.toBeEnabled();
    });

    test("leaving the field closes the list", async () => {
        await openSimulator();
        await searchContact("ada");
        expect(`${listbox} .o_oc_sim_person`).toHaveCount(1);
        await click(`${panel} legend`);
        await animationFrame();
        expect(listbox).toHaveCount(0);
        expect("input#oc-sim-contact").toHaveValue("ada");
    });

    test("a failed search shows a retry message", async () => {
        onRpc("oducustomer.profile", "search_read", () => {
            throw makeServerError({ message: "Access denied" });
        });
        await openSimulator();
        await searchContact("ada");
        expect(`${panel} .alert-danger`).toHaveText("Contact search failed. Try again.");
        expect(`${listbox} [role=status]`).toHaveText("No contacts found");
    });

    test("ignores answers to an outdated search", async () => {
        const first = deferred();
        const second = deferred();
        const pending = [first, second];
        onRpc("oducustomer.profile", "search_read", ({ kwargs }) => {
            expect.step(kwargs.domain.length ? kwargs.domain[2][2] : "all");
            return pending.shift();
        });
        await openSimulator();
        await searchContact("");
        await searchContact("grace");
        expect.verifySteps(["all", "grace"]);
        expect(`${listbox} [role=status]`).toHaveText("Searching…");
        second.resolve([{ id: 2, name: false, email: "grace@example.test", external_id: "C-2", subscribed: true }]);
        await animationFrame();
        expect(texts(`${listbox} strong`)).toEqual(["grace@example.test"]);

        first.resolve([{ id: 1, name: "Ada Lovelace", email: "ada@example.test", external_id: "C-1", subscribed: true }]);
        await animationFrame();
        expect(texts(`${listbox} strong`)).toEqual(["grace@example.test"]);
        expect(`${listbox} [role=status]`).toHaveCount(0);
    });

    test("ignores the failure of an outdated search", async () => {
        const first = deferred();
        let calls = 0;
        onRpc("oducustomer.profile", "search_read", () => (calls++ ? undefined : first));
        await openSimulator();
        await searchContact("");
        await searchContact("ada");
        expect(texts(`${listbox} strong`)).toEqual(["Ada Lovelace"]);
        first.reject(makeServerError({ message: "Timeout" }));
        await animationFrame();
        expect(`${panel} .alert-danger`).toHaveCount(0);
        expect(texts(`${listbox} strong`)).toEqual(["Ada Lovelace"]);
    });
});

describe("journey result", () => {
    test("shows the route, the steps and the outcome of a finished journey", async () => {
        await runFinishedJourney();
        expect(`${panel} header .text-truncate`).toHaveText("Ada Lovelace");
        expect(`${panel} .o_oc_sim_summary`).toHaveClass("state-done");
        expect(texts(`${panel} .o_oc_sim_summary strong`)).toEqual(["Journey finished"]);
        expect(texts(`${panel} .o_oc_sim_summary span`)).toEqual(["Reached Finish."]);
        expect(texts(`${panel} header summary`)).toEqual(["Simulation notes 1"]);
        expect(texts(`${panel} header li`)).toEqual(["Entry is assumed."]);
        expect(texts(counter)).toEqual(["1 / 3"]);
        expect(`${panel} [aria-label="Previous step"]`).not.toBeEnabled();
        expect(`${panel} [aria-label="Next step"]`).toBeEnabled();
        expect(playButton).toHaveText("Play");

        expect(".o_oc_sim_step").toHaveCount(3);
        expect(".o_oc_sim_step:eq(0)").toHaveAttribute("aria-current", "step");
        expect(".o_oc_sim_step:eq(1)").not.toHaveAttribute("aria-current");
        expect(texts(".o_oc_sim_step .o_oc_order")).toEqual(["1", "2", "3"]);
        expect(texts(".o_oc_sim_step > span.text-muted")).toEqual([
            "12/16/2026 10:00:00",
            "12/16/2026 10:00:00 → 12/16/2026 10:30:00",
            "12/16/2026 10:30:00",
        ]);
        // The label is repeated only when it differs from the step type.
        expect(texts(".o_oc_sim_step strong")).toEqual(["Email · Welcome", "Branch", "Email · Offer"]);
        expect(texts(".o_oc_sim_step .o_oc_sim_path")).toEqual(["Yes"]);
        expect(texts(".o_oc_sim_step:eq(1) small")).toEqual(["plan = pro", "orders ≥ 2"]);
        expect(texts(".o_oc_sim_step .fw-bold")).toEqual(["Hello Ada"]);
        expect(texts(".o_oc_sim_list summary")).toEqual(["Plain text preview"]);
        expect(texts(".o_oc_sim_preview")).toEqual(["Hi Ada, welcome aboard."]);

        // Canvas: route, order badges, focus, unused step and chosen ports.
        expect(node(11)).toHaveClass(["o_oc_route", "o_oc_focus"]);
        expect(node(12)).toHaveClass("o_oc_route");
        expect(node(12)).not.toHaveClass("o_oc_focus");
        expect(node(13)).toHaveClass("o_oc_route");
        expect(node(14)).toHaveClass("o_oc_unused");
        expect(node(0)).toHaveClass("o_oc_route");
        expect(texts(".o_oc_canvas .o_oc_title .o_oc_order")).toEqual(["1", "2", "3"]);
        expect(`${node(14)} .o_oc_title`).not.toBeEnabled();
        expect(`${node(12)} .o_oc_title`).toBeEnabled();
        expect(`${node(12)} [data-port=yes]`).toHaveClass("o_oc_chosen");
        expect(`${node(12)} [data-port=no]`).not.toHaveClass("o_oc_chosen");
        expect(".o_oc_edges > path.o_oc_route").toHaveCount(3);
        expect(".o_oc_edges > path:not(.o_oc_route)").toHaveCount(2);
        expect(".o_oc_edges > path.o_oc_route:eq(0)").toHaveAttribute("marker-end", "url(#oc-sim-arrow)");
    });

    test("steps can be browsed from the controls, the list and the canvas", async () => {
        await runFinishedJourney();
        await click(`${panel} [aria-label="Next step"]`);
        await animationFrame();
        expect(texts(counter)).toEqual(["2 / 3"]);
        expect(".o_oc_sim_step:eq(1)").toHaveAttribute("aria-current", "step");
        expect(node(12)).toHaveClass("o_oc_focus");
        expect(node(11)).not.toHaveClass("o_oc_focus");

        await click(`${panel} [aria-label="Previous step"]`);
        await animationFrame();
        expect(texts(counter)).toEqual(["1 / 3"]);

        await click(".o_oc_sim_step:eq(2)");
        await animationFrame();
        expect(texts(counter)).toEqual(["3 / 3"]);
        expect(`${panel} [aria-label="Next step"]`).not.toBeEnabled();
        expect(playButton).toHaveText("Replay");
        expect(node(13)).toHaveClass("o_oc_focus");

        await click(`${node(12)} .o_oc_title`);
        await animationFrame();
        expect(texts(counter)).toEqual(["2 / 3"]);
        // Let the scheduled scroll into view run against the real canvas and list.
        await animationFrame();
        expect(".o_oc_sim_step:eq(1)").toHaveAttribute("aria-current", "step");
    });

    test("plays the journey step by step and can be paused and replayed", async () => {
        await runFinishedJourney();
        await click(playButton);
        await animationFrame();
        expect(playButton).toHaveText("Pause");
        await advanceTime(1800);
        await animationFrame();
        expect(texts(counter)).toEqual(["2 / 3"]);
        expect(playButton).toHaveText("Pause");
        await advanceTime(1800);
        await animationFrame();
        expect(texts(counter)).toEqual(["3 / 3"]);
        expect(playButton).toHaveText("Replay");
        await advanceTime(3600);
        await animationFrame();
        expect(texts(counter)).toEqual(["3 / 3"]);

        await click(playButton);
        await animationFrame();
        expect(texts(counter)).toEqual(["1 / 3"]);
        expect(playButton).toHaveText("Pause");
        await click(playButton);
        await animationFrame();
        expect(playButton).toHaveText("Play");
        await advanceTime(3600);
        await animationFrame();
        expect(texts(counter)).toEqual(["1 / 3"]);

        // Moving by hand stops playback.
        await click(playButton);
        await click(`${panel} [aria-label="Next step"]`);
        await animationFrame();
        expect(playButton).toHaveText("Play");
        await advanceTime(3600);
        await animationFrame();
        expect(texts(counter)).toEqual(["2 / 3"]);
    });

    test("editing the scenario keeps the inputs and clears the route", async () => {
        await runFinishedJourney();
        await click(`${panel} header button:contains(Edit scenario)`);
        await animationFrame();
        expect(".o_oc_sim_setup").toHaveCount(1);
        expect(`${panel} .o_oc_sim_person strong`).toHaveText("Ada Lovelace");
        expect(".o_oc_node.o_oc_route, .o_oc_node.o_oc_unused").toHaveCount(0);
        expect(".o_oc_edges > path.o_oc_route").toHaveCount(0);
        expect(".o_oc_canvas .o_oc_order").toHaveCount(0);
        expect(runButton).toBeEnabled();
    });

    for (const [status, label, steps, routed] of [
        ["blocked", "Entry blocked", [], 0],
        ["waiting", "Journey paused", [{ step_id: 11, kind: "email", label: "Welcome", port: "", at: "2026-12-16 10:00:00", until: "2026-12-16 10:00:00", reason: "Waiting for the email" }], 0],
        ["exit", "Journey ended early", [
            { step_id: 11, kind: "email", label: "Welcome", port: "next", at: "2026-12-16 10:00:00", until: "2026-12-16 10:00:00", reason: "SMTP accepted" },
            { step_id: 12, kind: "branch", label: "Branch", port: "", at: "2026-12-16 10:00:00", until: "2026-12-16 10:00:00", reason: "Goal reached" },
        ], 1],
    ]) {
        test(`reports a ${status} journey`, async () => {
            await runFinishedJourney({ status, reason: `${label}.`, warnings: [], steps });
            expect(`${panel} .o_oc_sim_summary`).toHaveClass(`state-${status}`);
            expect(texts(`${panel} .o_oc_sim_summary strong`)).toEqual([label]);
            expect(texts(`${panel} .o_oc_sim_summary span`)).toEqual([`${label}.`]);
            expect(`${panel} header details`).toHaveCount(0);
            expect(".o_oc_sim_step").toHaveCount(steps.length);
            expect(".o_oc_edges > path.o_oc_route").toHaveCount(routed);
            // Finish is only on the route of a finished journey.
            expect(node(0)).toHaveClass("o_oc_unused");
            if (steps.length) {
                expect(texts(counter)).toEqual([`1 / ${steps.length}`]);
            } else {
                expect(counter).toHaveCount(0);
            }
            expect(`${panel} header .btn-group`).toHaveCount(steps.length > 1 ? 1 : 0);
            expect(".o_oc_sim_path").toHaveCount(0);
        });
    }
});

describe("running", () => {
    test("disables the form while the simulation runs", async () => {
        const answer = deferred();
        mockSimulate(() => answer);
        await openSimulator();
        await chooseContact("ada");
        await click(runButton);
        await animationFrame();
        expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, DEFAULT_OPTIONS]]]);
        expect(runButton).not.toBeEnabled();
        expect(`${runButton} .spinner-border`).toHaveCount(1);
        expect(`${panel} fieldset`).toHaveAttribute("disabled");

        answer.resolve(finishedResult());
        await animationFrame();
        expect(texts(counter)).toEqual(["1 / 3"]);
    });

    test("shows the server message when the simulation is refused", async () => {
        mockSimulate(() => {
            throw makeServerError({ type: "ValidationError", message: "Choose an existing contact." });
        });
        await openSimulator();
        await chooseContact("ada");
        await click(runButton);
        await animationFrame();
        expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, DEFAULT_OPTIONS]]]);
        expect(`${panel} .alert-danger`).toHaveText("Choose an existing contact.");
        expect(runButton).toBeEnabled();
        expect(`${runButton} .spinner-border`).toHaveCount(0);
    });

    test("shows a generic message when the failure has no server message", async () => {
        // A gateway error reaches the client as a connection error, without server data.
        mockSimulate(() => new Response("Bad gateway", { status: 502 }));
        await openSimulator();
        await chooseContact("ada");
        await click(runButton);
        await animationFrame();
        expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, DEFAULT_OPTIONS]]]);
        expect(`${panel} .alert-danger`).toHaveText("Simulation failed. Check the scenario and try again.");
    });

    for (const [name, steps] of [
        ["an unknown step", [{ step_id: 99, kind: "email", port: "next" }]],
        ["a transition that is no longer drawn", [
            { step_id: 11, kind: "email", port: "next" },
            { step_id: 13, kind: "email", port: "next" },
        ]],
    ]) {
        test(`asks to reload when the result has ${name}`, async () => {
            await runFinishedJourney({ ...finishedResult(), steps });
            expect(`${panel} .alert-danger`).toHaveText("The workflow changed. Reload the designer and try again.");
            expect(".o_oc_sim_setup").toHaveCount(1);
            expect(".o_oc_node.o_oc_route").toHaveCount(0);
            expect(runButton).toBeEnabled();
        });
    }

    for (const outcome of ["resolve", "reject"]) {
        test(`ignores a run that ends (${outcome}) after leaving the simulator`, async () => {
            const answer = deferred();
            mockSimulate(() => answer);
            await openSimulator();
            await chooseContact("ada");
            await click(runButton);
            await animationFrame();
            expect.verifySteps([["workflow_simulate", [[CAMPAIGN_ID], 1, DEFAULT_OPTIONS]]]);
            await click(".o_oc_tools button:contains(Exit simulation)");
            await animationFrame();
            if (outcome === "resolve") {
                answer.resolve(finishedResult());
            } else {
                answer.reject(makeServerError({ message: "Too late" }));
            }
            await animationFrame();
            expect(panel).toHaveCount(0);
            expect(".o_oc_node.o_oc_route").toHaveCount(0);

            await click(".o_oc_tools .btn-primary:contains(Simulate)");
            await animationFrame();
            expect(".o_oc_sim_setup").toHaveCount(1);
            expect(`${panel} .alert-danger`).toHaveCount(0);
            expect(runButton).not.toBeEnabled();
            expect(`${runButton} .spinner-border`).toHaveCount(0);
        });
    }
});

describe("WorkflowSimulation outside the designer", () => {
    const layout = {
        trigger: "manual",
        nodes: [
            { id: 11, index: 0, kind: "email", name: "Welcome", outputs: { next: false }, port_labels: {} },
            { id: 0, index: 1, kind: "finish", name: "Finish", outputs: {} },
        ],
    };

    test("run() does nothing until a scenario is open, a contact chosen and no run is pending", async () => {
        const orm = { call: async (...args) => expect.step(args) };
        const sim = new WorkflowSimulation(orm, CAMPAIGN_ID, () => null);
        expect(sim.active).toBe(false);
        await sim.run();
        sim.open(layout);
        expect(sim.active).toBe(true);
        // Triggers without payload (segment, date, manual) have no trigger input.
        expect(sim.triggerLabel).toBe(undefined);
        await sim.run();
        sim.choose({ id: 1, name: "Ada" });
        sim.state.busy = true;
        await sim.run();
        expect.verifySteps([]);
        expect(sim.state.result).toBe(null);
    });

    test("tolerates a missing canvas and an empty timestamp", async () => {
        const result = {
            status: "done", reason: "Reached Finish.", warnings: [],
            steps: [{ step_id: 11, kind: "email", port: "next", at: "2026-12-16 10:00:00" }],
        };
        const orm = { call: async (...args) => { expect.step(args[1]); return result; } };
        const sim = new WorkflowSimulation(orm, CAMPAIGN_ID, () => null);
        sim.open(layout);
        sim.choose({ id: 1, name: "Ada" });
        await sim.run();
        expect.verifySteps(["workflow_simulate"]);
        expect(sim.state.edges).toEqual({ "11next": true });
        expect(sim.nodeClass(11)).toBe(" o_oc_route o_oc_focus");
        // The scheduled scroll has no viewport or panel to act on.
        await animationFrame();
        expect(sim.panel()).toBe(undefined);
        expect(sim.timestamp(false)).toBe("");
        expect(sim.timestamp("2026-12-16 10:00:00")).toMatch(/12\/16\/2026/);
        sim.close();
        expect(sim.active).toBe(false);
        expect(queryFirst(".o_oc_sim_panel")).toBe(null);
    });
});

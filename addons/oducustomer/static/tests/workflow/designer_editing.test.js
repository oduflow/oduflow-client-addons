import { expect, test } from "@odoo/hoot";
import { click, queryAllAttributes, queryAllProperties, queryAllTexts } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import { contains, onRpc } from "@web/../tests/web_test_helpers";

import {
    CAMPAIGN,
    OducustomerStep,
    defineDesignerModels,
    draftGraph,
    graph,
    mountDesigner,
    serveGraphs,
    step,
} from "./designer_test_helpers";

defineDesignerModels();

const node = (id) => `.o_oc_node[data-id='${id}']`;
const title = (id) => `${node(id)} .o_oc_title`;
const port = (id, name) => `${node(id)} .o_oc_ports button[data-port='${name}']`;
const loaded = `workflow_graph [[${CAMPAIGN}]]`;

/** Draft workflow using every kind of outgoing path. */
function pathsGraph() {
    return graph({
        nodes: [
            step({ id: 31, kind: "email", name: "Welcome", sequence: 10, outputs: { next: 32 } }),
            step({ id: 32, kind: "until", name: "Await purchase", sequence: 20, outputs: { matched: 33, timeout: false } }),
            step({
                id: 33, kind: "split", name: "By plan", sequence: 30,
                port_labels: { route_7: "Pro", route_8: "Free" },
                outputs: { route_7: 34, route_8: false, otherwise: false },
            }),
            step({
                id: 34, kind: "query", name: "Find orders", sequence: 40,
                port_labels: { query_found: "Records found", query_empty: "No records found" },
                outputs: { query_found: 35, query_empty: false },
            }),
            step({ id: 35, kind: "wait", name: "Wait a day", sequence: 50, outputs: { next: false } }),
        ],
    });
}

function recordWrites() {
    onRpc("oducustomer.step", "write", ({ args }) => {
        expect.step(["oducustomer.step", ...args]);
        return true;
    });
    onRpc("oducustomer.route", "write", ({ args }) => {
        expect.step(["oducustomer.route", ...args]);
        return true;
    });
}

test("connects each kind of outgoing path to a later step or to Finish", async () => {
    serveGraphs(pathsGraph());
    recordWrites();
    await mountDesigner();
    expect.verifySteps([loaded]);

    expect(queryAllTexts(`${node(32)} .o_oc_ports button`)).toEqual(["Condition met ↓", "Timeout ↓"]);
    expect(queryAllTexts(`${node(33)} .o_oc_ports button`)).toEqual(["Pro ↓", "Free ↓", "All others ↓"]);
    expect(queryAllTexts(`${node(34)} .o_oc_ports button`)).toEqual(["Records found ↓", "No records found ↓"]);

    const cases = [
        [31, "next", 0, ["oducustomer.step", [31], { next_id: false, finish_here: true }]],
        [31, "next", 33, ["oducustomer.step", [31], { next_id: 33, finish_here: false }]],
        [32, "matched", 35, ["oducustomer.step", [32], { yes_id: 35 }]],
        [32, "timeout", 34, ["oducustomer.step", [32], { no_id: 34 }]],
        [33, "route_8", 35, ["oducustomer.route", [8], { target_id: 35 }]],
        [33, "otherwise", 0, ["oducustomer.step", [33], { no_id: false }]],
        [34, "query_found", 0, ["oducustomer.step", [34], { yes_id: false }]],
        [34, "query_empty", 35, ["oducustomer.step", [34], { no_id: 35 }]],
    ];
    for (const [source, name, target, write] of cases) {
        await contains(port(source, name)).click();
        await contains(title(target)).click();
        expect.verifySteps([write, loaded]);
        // The reloaded graph ends the connection.
        expect(".o_oc_hint[role=status]").toHaveCount(0);
    }
});

test("asks for a later step while connecting and can be cancelled", async () => {
    serveGraphs(pathsGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);

    await contains(port(33, "route_8")).click();
    expect(".o_oc_hint[role=status]").toHaveText(/^Free\s+· By plan\s+Choose a later step or Finish\.\s+Cancel$/);
    // Earlier steps and the step itself cannot be targets; later steps and Finish can.
    expect(queryAllProperties(".o_oc_title", "disabled")).toEqual([true, true, true, false, false, false]);
    expect(".o_oc_hint:contains(Select a step to edit it)").toHaveCount(0);

    await contains(".o_oc_hint[role=status] button:contains(Cancel)").click();
    expect(".o_oc_hint[role=status]").toHaveCount(0);
    expect(".o_oc_hint").toHaveText("Select a step to edit it. Select an outgoing arrow to connect it.");
    expect(queryAllProperties(".o_oc_title", "disabled")).toEqual([false, false, false, false, false, true]);
});

test("locks the designer while a connection is being saved", async () => {
    const saved = Promise.withResolvers();
    serveGraphs(pathsGraph());
    onRpc("oducustomer.step", "write", async ({ args }) => {
        expect.step(args);
        await saved.promise;
        return true;
    });
    await mountDesigner();
    expect.verifySteps([loaded]);

    await contains(port(34, "query_empty")).click();
    await contains(title(35)).click();
    expect.verifySteps([[[34], { no_id: 35 }]]);
    expect(".o_oc_tools button:contains(Simulate)").not.toBeEnabled();
    expect(queryAllProperties(".o_oc_title", "disabled")).toEqual(Array(6).fill(true));
    expect(queryAllProperties(".o_oc_ports button", "disabled").every(Boolean)).toBe(true);

    saved.resolve();
    await animationFrame();
    await animationFrame();
    expect.verifySteps([loaded]);
    expect(".o_oc_tools button:contains(Simulate)").toBeEnabled();
    expect(title(35)).toBeEnabled();
});

test("selects steps to copy into another draft", async () => {
    serveGraphs(draftGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);

    await contains(".o_oc_tools button:contains(Copy steps)").click();
    expect(".o_oc_tools .align-items-center span").toHaveText("Select the steps to copy.");
    expect(".o_oc_tools button:contains(Copy to draft)").toHaveText("Copy to draft (0)");
    expect(".o_oc_tools button:contains(Copy to draft)").not.toBeEnabled();
    expect(".o_oc_tools button:contains(Simulate), .o_oc_tools button:contains(Add email)").toHaveCount(0);
    expect(".o_oc_hint").toHaveCount(0);
    expect(queryAllAttributes(".o_oc_title", "aria-pressed")).toEqual(["false", "false", "false", null]);
    expect(queryAllProperties(".o_oc_ports button", "disabled").every(Boolean)).toBe(true);

    await click(title(11));
    await click(title(13));
    await animationFrame();
    expect(".o_oc_tools button:contains(Copy to draft)").toHaveText("Copy to draft (2)");
    expect(queryAllAttributes(".o_oc_title", "aria-pressed")).toEqual(["true", "false", "true", null]);
    expect(node(11)).toHaveClass("o_oc_selected");

    await contains(title(11)).click();
    expect(".o_oc_tools button:contains(Copy to draft)").toHaveText("Copy to draft (1)");
    expect(node(11)).not.toHaveClass("o_oc_selected");

    await contains(".o_oc_tools button:contains(Copy to draft)").click();
    expect.verifySteps([{
        type: "ir.actions.act_window",
        name: "Copy workflow steps",
        res_model: "oducustomer.workflow.copy",
        views: [[false, "form"]],
        target: "new",
        context: { default_source_id: CAMPAIGN, default_step_ids: [[6, 0, [13]]] },
    }]);

    await contains(".o_oc_tools button:contains(Cancel)").click();
    expect(".o_oc_tools button:contains(Copy to draft)").toHaveCount(0);
    expect(queryAllTexts(".o_oc_tools .flex-wrap:first button")).toEqual(["Simulate", "Copy steps"]);
    expect(".o_oc_selected").toHaveCount(0);
    expect(".o_oc_title[aria-pressed]").toHaveCount(0);
});

test("prefills new steps with their kind, campaign, next sequence and starting paths", async () => {
    serveGraphs(draftGraph());
    onRpc("oducustomer.step", "onchange", ({ kwargs }) => {
        expect.step(Object.fromEntries(Object.entries(kwargs.context).filter(([key]) => key.startsWith("default_"))));
    });
    await mountDesigner();
    expect.verifySteps([loaded]);

    const base = { default_campaign_id: CAMPAIGN, default_sequence: 40 };
    const pathsAB = [
        [0, 0, { name: "Path A", sequence: 10, share: 50 }],
        [0, 0, { name: "Path B", sequence: 20, share: 50 }],
    ];
    const cases = [
        ["Add email", "Email", { default_kind: "email" }],
        ["Add Wait Until", "Wait Until", { default_kind: "until", default_wait_mode: "paths" }],
        ["Add Multi-Split", "Multi-Split", { default_kind: "split", default_route_ids: pathsAB }],
        ["Add Random Cohort", "Random Cohort", { default_kind: "cohort", default_route_ids: pathsAB }],
        ["Add experiment", "Path experiment", {
            default_kind: "experiment",
            default_route_ids: [
                [0, 0, { name: "Holdout", sequence: 10, share: 50, is_control: true }],
                [0, 0, { name: "Treatment", sequence: 20, share: 50 }],
            ],
        }],
        ["Query Collection", "Query Collection", { default_kind: "collection" }],
    ];
    for (const [button, dialogTitle, defaults] of cases) {
        await contains(`.o_oc_tools button:contains(${button})`).click();
        expect(".modal .modal-title").toHaveText(dialogTitle);
        expect.verifySteps([{ ...base, ...defaults }]);
        // Discarding reloads the graph, which may have changed meanwhile.
        await contains(".modal .o_form_button_cancel").click();
        expect(".modal").toHaveCount(0);
        expect.verifySteps([loaded]);
    }
});

test("reloads the graph after saving a new step", async () => {
    serveGraphs(draftGraph(), draftGraph({
        nodes: [...draftGraph().nodes, step({ id: 14, kind: "email", name: "Reminder", sequence: 40 })],
    }));
    onRpc("oducustomer.step", "web_save", ({ args }) => {
        expect.step(args[1]);
    });
    await mountDesigner();
    expect.verifySteps([loaded]);

    await contains(".o_oc_tools button:contains(Add email)").click();
    await contains(".modal .o_field_widget[name='name'] input").edit("Reminder");
    await contains(".modal .o_form_button_save").click();
    expect.verifySteps([{ name: "Reminder", kind: "email" }, loaded]);
    expect(".modal").toHaveCount(0);
    expect(queryAllTexts(".o_oc_node .o_oc_type")).toEqual(["1 · Email", "2 · Branch", "3 · Wait", "4 · Email", "Finish"]);
});

test("edits an existing draft step from its card", async () => {
    OducustomerStep._records = [{ id: 12, name: "Opened?", kind: "branch", sequence: 20 }];
    serveGraphs(draftGraph());
    onRpc("oducustomer.step", "web_read", ({ args }) => {
        expect.step(`web_read ${JSON.stringify(args[0])}`);
    });
    await mountDesigner();
    expect.verifySteps([loaded]);

    await contains(title(12)).click();
    expect.verifySteps(["web_read [12]"]);
    expect(".modal .modal-title").toHaveText("Opened?");
    expect(".modal .o_field_widget[name='name'] input").toHaveValue("Opened?");

    await contains(".modal .o_form_button_cancel").click();
    expect.verifySteps([loaded]);
});

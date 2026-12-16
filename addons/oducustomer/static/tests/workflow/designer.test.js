import { expect, test } from "@odoo/hoot";
import { click, queryAllAttributes, queryAllProperties, queryAllTexts, queryAttribute } from "@odoo/hoot-dom";
import { animationFrame, mockTimeZone } from "@odoo/hoot-mock";
import { contains, onRpc } from "@web/../tests/web_test_helpers";
import { router } from "@web/core/browser/router";

import {
    CAMPAIGN,
    OUTCOME_VIEW,
    OducustomerStep,
    defineDesignerModels,
    draftGraph,
    graph,
    liveGraph,
    mountDesigner,
    serveGraphs,
    step,
} from "./designer_test_helpers";

defineDesignerModels();

const node = (id) => `.o_oc_node[data-id='${id}']`;
const top = (id) => parseFloat(queryAttribute(node(id), "style").match(/top: ?([\d.]+)px/)[1]);

test("draws a draft workflow with its steps, outgoing paths and authoring tools", async () => {
    serveGraphs(draftGraph());
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    expect(".o_last_breadcrumb_item").toHaveText("Welcome journey");
    expect(".o_oc_tools h2").toHaveText("Workflow designer");
    expect(queryAllTexts(".o_oc_tools .flex-wrap:first button")).toEqual(["Simulate", "Copy steps"]);
    expect(queryAllTexts(".o_oc_tools .flex-wrap:last button")).toEqual([
        "Add email", "Add wait", "Add Wait Until", "Add Time Window", "Add branch", "Add Multi-Split",
        "Add Random Cohort", "Add experiment", "Set Journey Attributes", "Send Event", "Manual Segment Update",
        "Create or Update Person", "Batch Update", "Query Objects", "Query Collection",
    ]);
    expect(".o_oc_hint").toHaveText("Select a step to edit it. Select an outgoing arrow to connect it.");

    expect(queryAllTexts(".o_oc_node .o_oc_type")).toEqual(["1 · Email", "2 · Branch", "3 · Wait", "Finish"]);
    expect(queryAllTexts(".o_oc_node .o_oc_title strong")).toEqual(["Welcome", "Opened?", "Wait a day"]);
    expect(queryAllTexts(`${node(12)} .o_oc_ports button`)).toEqual(["Yes ↓", "No ↓"]);
    expect(`${node(0)} .o_oc_ports`).toHaveCount(0);
    expect(`${node(0)} .o_oc_title`).not.toBeEnabled();
    // Draft steps have no live counts.
    expect(".o_oc_waiting, .o_oc_exited, .o_oc_email_stats, .o_oc_branch_count").toHaveCount(0);

    // One row per step, top to bottom, Finish last.
    expect(top(11)).toBeLessThan(top(12));
    expect(top(12)).toBeLessThan(top(13));
    expect(top(13)).toBeLessThan(top(0));
    // One arrow per output; the "No" path skips a row and runs down the Finish lane.
    expect(queryAllAttributes(".o_oc_edges > path", "class")).toEqual(["edge-next", "edge-yes", "edge-no", "edge-next"]);
    expect(queryAttribute("path.edge-no", "d")).toMatch(/^M [\d.]+ [\d.]+ Q .* H 35 Q 25 .* V .* H /);
    expect(queryAttribute("path.edge-yes", "d")).toMatch(/^M [\d.]+ [\d.]+ C /);
    expect(queryAllAttributes(".o_oc_edges > path", "marker-end")).toEqual(Array(4).fill("url(#oc-arrow)"));
});

test("hides the step tools of an empty workflow and keeps Finish inert", async () => {
    serveGraphs(graph({ nodes: [] }));
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    expect(queryAllTexts(".o_oc_node .o_oc_type")).toEqual(["Finish"]);
    expect(".o_oc_tools button:contains(Simulate)").toHaveCount(0);
    expect(".o_oc_tools button:contains(Copy steps)").toHaveCount(0);
    expect(".o_oc_tools button:contains(Add email)").toHaveCount(1);
    expect(".o_oc_edges > path").toHaveCount(0);
    expect(".o_oc_title").not.toBeEnabled();
});

test("loads the campaign given as record id and stores it in the URL state", async () => {
    serveGraphs(draftGraph({ name: "Reactivation" }));
    await mountDesigner({ params: {}, options: { props: { resId: 9 } } });

    expect.verifySteps(["workflow_graph [[9]]"]);
    expect(".o_last_breadcrumb_item").toHaveText("Reactivation");
    expect(router.current.action).toBe("email-workflow");
    expect(router.current.resId).toBe(9);
});

test("shows live waiting, exit, email and path counts of a running workflow", async () => {
    mockTimeZone(0);
    serveGraphs(liveGraph());
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    expect(".o_oc_tools .text-muted").toHaveText("Statistics updated 12/16/2026 10:30:00");
    expect(".o_oc_tools button:contains(Add email)").toHaveCount(0);
    expect(".o_oc_hint").toHaveCount(0);

    expect(queryAllTexts(".o_oc_waiting")).toEqual(["4 waiting", "0 waiting", "0 waiting", "1 waiting"]);
    expect(`${node(21)} .o_oc_waiting`).toHaveClass("has-waiters");
    expect(`${node(22)} .o_oc_waiting`).not.toHaveClass("has-waiters");
    expect(`${node(21)} .o_oc_waiting`).toHaveAttribute("aria-label", "Welcome · 4 waiting");
    expect(".o_oc_exited").toHaveCount(1);
    expect(`${node(21)} .o_oc_exited`).toHaveText("2 exited here");

    const metrics = `${node(21)} .o_oc_email_stats button`;
    expect(queryAllAttributes(metrics, "aria-label")).toEqual([
        "Welcome · SMTP accepted · 2000",
        "Welcome · Opened · 500 · 25%",
        "Welcome · Clicked · Tracking off",
        "Welcome · Converted · 1 · <0.1%",
        "Welcome · Skipped · 3",
        "Welcome · Unconfirmed · 1",
    ]);
    expect(`${metrics}[data-metric='click']`).not.toBeEnabled();
    expect(`${metrics}[data-metric='converted']`).toHaveAttribute("title", "purchase");
    expect(`${metrics}[data-metric='open']`).not.toHaveAttribute("title");

    const paths = `${node(22)} .o_oc_branch_count`;
    expect(queryAllAttributes(paths, "aria-label")).toEqual([
        "Opened? · Yes · 3 passed · 75%",
        "Opened? · No · 0 passed · 0%",
    ]);
    expect(queryAllAttributes(paths, "title")).toEqual([
        "Yes · 3 of 4 distinct contacts who took a path at this step",
        "No · 0 of 4 distinct contacts who took a path at this step",
    ]);
    const routes = `${node(23)} .o_oc_branch_count`;
    expect(queryAllAttributes(routes, "aria-label")).toEqual([
        "Offer test · Holdout · 0 passed · —",
        "Offer test · Treatment · 0 passed · —",
    ]);
    expect(queryAttribute(`${routes}:first`, "title")).toBe(
        "Holdout · No contacts have taken a path at this step yet"
    );
    // The held-out control group leaves the experiment through the Finish lane.
    expect(queryAllAttributes(".o_oc_edges > path", "class")).toEqual([
        "edge-next", "edge-yes", "edge-no", "edge-holdout", "edge-route_6", "edge-next",
    ]);
    expect(queryAttribute("path.edge-holdout", "d")).toMatch(/ V .* H /);

    // Running workflows cannot be rewired.
    expect(`${node(24)} .o_oc_ports button`).toHaveText("Next ↓");
    expect(`${node(24)} .o_oc_ports button`).not.toBeEnabled();
});

test("shows placeholders while the first statistics are being prepared", async () => {
    serveGraphs(liveGraph({
        refreshed_at: false,
        nodes: liveGraph().nodes.map((n) => ({ ...n, waiting_count: null })),
    }));
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    expect(".o_oc_tools .text-muted").toHaveText("Preparing statistics…");
    expect(`${node(21)} .o_oc_waiting`).toHaveText("— waiting");
    expect(queryAllAttributes(`${node(21)} .o_oc_email_stats button`, "aria-label")).toEqual([
        "Welcome · SMTP accepted · —",
        "Welcome · Opened · —",
        "Welcome · Clicked · Tracking off",
        "Welcome · Converted · —",
        "Welcome · Skipped · 3",
        "Welcome · Unconfirmed · 1",
    ]);
    expect(queryAllTexts(`${node(22)} .o_oc_branch_count strong`)).toEqual(["— passed", "— passed"]);
    expect(queryAllAttributes(`${node(22)} .o_oc_branch_count`, "title")).toEqual([
        "Preparing statistics…",
        "Preparing statistics…",
    ]);
});

test("sizes email steps for their metrics and branch steps for their path labels", async () => {
    serveGraphs(liveGraph());
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    const style = (id) => queryAttribute(node(id), "style");
    // Base 108 (live) + exited 26 + email block 7 + 6 metrics x 25.
    expect(style(21)).toMatch(/width: ?236px; ?height: ?291px/);
    // Base 108 + path counts 20; each port widens to its "3 passed · 75%" label (14 x 8 + 16).
    expect(style(22)).toMatch(/width: ?256px; ?height: ?128px/);
    expect(style(24)).toMatch(/width: ?236px; ?height: ?108px/);
});

test("opens the contacts behind each email metric", async () => {
    serveGraphs(liveGraph());
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    const delivery = [["campaign_id", "=", CAMPAIGN], ["journey_id", "!=", false], ["step_sequence", "=", 1]];
    const metric = (key) => `${node(21)} .o_oc_email_stats button[data-metric='${key}']`;
    const profiles = (name, extra) => ({
        type: "ir.actions.act_window",
        name,
        res_model: "oducustomer.profile",
        views: [[false, "list"], [false, "form"]],
        domain: [["delivery_ids", "any", [...delivery, ["state", "=", "accepted"], ...extra]]],
    });

    await click(metric("accepted"));
    await click(metric("open"));
    await click(metric("converted"));
    await click(metric("skipped"));
    await animationFrame();
    expect.verifySteps([
        profiles("Welcome · SMTP accepted", []),
        profiles("Welcome · Opened", [["tracker_ids", "any", [["kind", "=", "open"], ["hits", ">", 0]]]]),
        profiles("Welcome · Converted", [["conversion_ids", "any", []]]),
        {
            type: "ir.actions.act_window",
            name: "Welcome · Skipped",
            res_model: "oducustomer.delivery",
            views: [[OUTCOME_VIEW, "list"], [false, "form"]],
            domain: [...delivery, ["state", "=", "skipped"]],
        },
    ]);
});

test("opens the waiting, exited and path contacts of a step", async () => {
    serveGraphs(liveGraph());
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    await click(`${node(24)} .o_oc_waiting`);
    await click(`${node(21)} .o_oc_exited`);
    await click(`${node(22)} .o_oc_branch_count[data-port='yes']`);
    await click(`${node(23)} .o_oc_branch_count[data-port='route_6']`);
    await animationFrame();
    expect.verifySteps([
        {
            type: "ir.actions.act_window",
            name: "Waiting contacts · Wait a day",
            res_model: "oducustomer.waiting.contact",
            views: [[false, "list"]],
            domain: [["campaign_id", "=", CAMPAIGN], ["step_number", "=", 4]],
        },
        {
            type: "ir.actions.act_window",
            name: "Exited contacts · Welcome",
            res_model: "oducustomer.exit.contact",
            context: {
                exit_summary: {
                    campaign: CAMPAIGN, step: 1, total: 2, updated: "2026-12-16 10:30:00",
                    reasons: [{ key: "goal", label: "Goal reached", count: 2 }],
                },
            },
            views: [[false, "list"]],
            domain: [["campaign_id", "=", CAMPAIGN], ["step_number", "=", 1]],
        },
        {
            type: "ir.actions.act_window",
            name: "Opened? · Yes",
            res_model: "oducustomer.branch.contact",
            views: [[false, "list"]],
            domain: [["campaign_id", "=", CAMPAIGN], ["step_number", "=", 2], ["branch_port", "=", "yes"]],
        },
        {
            type: "ir.actions.act_window",
            name: "Offer test · Treatment",
            res_model: "oducustomer.branch.contact",
            views: [[false, "list"]],
            domain: [["campaign_id", "=", CAMPAIGN], ["step_number", "=", 3], ["branch_port", "=", "route_6"]],
        },
    ]);
});

test("previews the record trigger from the designer", async () => {
    const preview = { type: "ir.actions.act_window", res_model: "res.partner", views: [[false, "list"]] };
    serveGraphs(draftGraph({ trigger: "object", object_trigger: "Contact · Record updated · city" }));
    onRpc("oducustomer.campaign", "action_preview_object", ({ args }) => {
        expect.step(`action_preview_object ${JSON.stringify(args)}`);
        return preview;
    });
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    expect(".o_oc_hint:first strong").toHaveText("Contact · Record updated · city");
    await contains(".o_oc_hint button:contains(Preview record trigger)").click();
    expect.verifySteps([`action_preview_object [[${CAMPAIGN}]]`, preview]);
});

test("shows a step of a running workflow read-only", async () => {
    OducustomerStep._records = [{ id: 24, name: "Wait a day", kind: "wait", sequence: 40 }];
    serveGraphs(liveGraph());
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    await contains(`${node(24)} .o_oc_title`).click();
    expect(".modal .modal-title").toHaveText("Wait a day");
    expect(".modal .o_field_widget[name='name']").toHaveText("Wait a day");
    expect(".modal .o_field_widget[name='name'] input").toHaveCount(0);
});

test("keeps the layout of steps whose only output is a later step on the same row", async () => {
    // Two parallel routes land on two steps of the same row; Finish follows both.
    serveGraphs(graph({
        nodes: [
            step({ id: 41, kind: "split", name: "Split", outputs: { route_1: 42, route_2: 43, otherwise: false },
                port_labels: { route_1: "Path A", route_2: "Path B" } }),
            step({ id: 42, kind: "email", name: "A", outputs: { next: false } }),
            step({ id: 43, kind: "email", name: "B", outputs: { next: false } }),
        ],
    }));
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    expect(top(42)).toBe(top(43));
    expect(top(41)).toBeLessThan(top(42));
    expect(top(42)).toBeLessThan(top(0));
    const left = (id) => parseFloat(queryAttribute(node(id), "style").match(/left: ?([\d.]+)px/)[1]);
    expect(left(42)).toBeLessThan(left(43));
    expect(queryAllTexts(`${node(41)} .o_oc_ports button`)).toEqual(["Path A ↓", "Path B ↓", "All others ↓"]);
    expect(".o_oc_edges > path").toHaveCount(5);
});

test("shows zero counts without rates for an email nobody has received yet", async () => {
    serveGraphs(liveGraph({
        nodes: [step({
            id: 61, kind: "email", name: "Launch", sequence: 10, waiting_count: 0, exited_count: 0,
            email_stats: {}, email_tracking: { open: true, click: true }, conversion_goal: "purchase",
        })],
    }));
    await mountDesigner();
    expect.verifySteps([`workflow_graph [[${CAMPAIGN}]]`]);

    const metrics = `${node(61)} .o_oc_email_stats button`;
    expect(queryAllAttributes(metrics, "aria-label")).toEqual([
        "Launch · SMTP accepted · 0",
        "Launch · Opened · 0 · —",
        "Launch · Clicked · 0 · —",
        "Launch · Converted · 0 · —",
    ]);
    expect(queryAllProperties(metrics, "disabled")).toEqual([false, false, false, false]);
});

import { expect } from "@odoo/hoot";
import { animationFrame } from "@odoo/hoot-mock";
import {
    defineModels,
    fields,
    getService,
    models,
    mountWebClient,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";

import { defineOducustomerModels } from "@oducustomer/../tests/oducustomer_test_helpers";

export const CAMPAIGN = 7;
export const STEP_VIEW = 77;
export const OUTCOME_VIEW = 88;

export class OducustomerCampaign extends models.Model {
    _name = "oducustomer.campaign";

    name = fields.Char();
}

export class OducustomerStep extends models.Model {
    _name = "oducustomer.step";

    name = fields.Char();
    kind = fields.Char();
    sequence = fields.Integer();

    _views = {
        [`form,${STEP_VIEW}`]: `<form><field name="name"/><field name="kind"/></form>`,
    };
}

export class OducustomerRoute extends models.Model {
    _name = "oducustomer.route";

    name = fields.Char();
}

export function defineDesignerModels() {
    defineOducustomerModels();
    defineModels([OducustomerCampaign, OducustomerStep, OducustomerRoute]);
}

/** One node as returned by `oducustomer.campaign.workflow_graph()` (workflow.py). */
export function step(values) {
    return {
        exited_count: null,
        exit_reasons: null,
        waiting_count: null,
        email_stats: null,
        conversion_goal: null,
        email_tracking: null,
        passed_contacts: 0,
        passed_counts: null,
        locked_ports: [],
        port_labels: {},
        outputs: { next: false },
        ...values,
    };
}

export function graph(values) {
    return {
        name: "Welcome journey",
        draft: true,
        trigger: "event",
        trigger_event: "signup",
        refreshed_at: false,
        view_id: STEP_VIEW,
        outcome_view_id: OUTCOME_VIEW,
        nodes: [],
        ...values,
    };
}

/** Draft workflow: email -> branch (yes: wait, no: Finish) -> wait -> Finish. */
export function draftGraph(values) {
    return graph({
        nodes: [
            step({ id: 11, kind: "email", name: "Welcome", sequence: 10, outputs: { next: 12 } }),
            step({ id: 12, kind: "branch", name: "Opened?", sequence: 20, outputs: { yes: 13, no: false } }),
            step({ id: 13, kind: "wait", name: "Wait a day", sequence: 30, outputs: { next: false } }),
        ],
        ...values,
    });
}

/** Running workflow with live counts, as `workflow_graph` returns it after a summary refresh. */
export function liveGraph(values) {
    return graph({
        draft: false,
        refreshed_at: "2026-12-16 10:30:00",
        nodes: [
            step({
                id: 21, kind: "email", name: "Welcome", sequence: 10, waiting_count: 4, exited_count: 2,
                exit_reasons: [{ key: "goal", label: "Goal reached", count: 2 }],
                email_stats: { accepted: 2000, open: 500, click: 0, converted: 1, skipped: 3, failed: 0, unknown: 1 },
                email_tracking: { open: true, click: false }, conversion_goal: "purchase",
                passed_contacts: 2000, outputs: { next: 22 },
            }),
            step({
                id: 22, kind: "branch", name: "Opened?", sequence: 20, waiting_count: 0, exited_count: 0,
                passed_contacts: 4, passed_counts: { yes: 3 }, outputs: { yes: 23, no: false },
            }),
            step({
                id: 23, kind: "experiment", name: "Offer test", sequence: 30, waiting_count: 0, exited_count: 0,
                passed_contacts: 0, passed_counts: {}, locked_ports: ["route_5"],
                port_labels: { route_5: "Holdout", route_6: "Treatment" },
                outputs: { route_5: false, route_6: 24 },
            }),
            step({
                id: 24, kind: "wait", name: "Wait a day", sequence: 40, waiting_count: 1, exited_count: 0,
                outputs: { next: false },
            }),
        ],
        ...values,
    });
}

/**
 * Answers `workflow_graph` with the given graphs in turn (the last one repeats) and records each call.
 * A graph may be a promise to hold the answer back.
 */
export function serveGraphs(...graphs) {
    let index = 0;
    onRpc("oducustomer.campaign", "workflow_graph", ({ args }) => {
        expect.step(`workflow_graph ${JSON.stringify(args)}`);
        const answer = graphs[Math.min(index++, graphs.length - 1)];
        return typeof answer === "function" ? answer() : answer;
    });
}

/**
 * Mounts the web client, records the window actions the designer opens instead of executing them,
 * then opens the designer client action. With `pending`, returns as soon as the action is requested
 * (its `workflow_graph` answer may still be held back).
 */
export async function mountDesigner({ params = { campaign_id: CAMPAIGN }, options, pending = false } = {}) {
    await mountWebClient();
    const action = getService("action");
    patchWithCleanup(action, {
        doAction(request, opts) {
            if (request?.type === "ir.actions.client") {
                return super.doAction(request, opts);
            }
            expect.step(request);
            return Promise.resolve(true);
        },
    });
    const opened = action.doAction({ type: "ir.actions.client", tag: "oducustomer.workflow", params }, options);
    if (pending) {
        await animationFrame();
        return;
    }
    await opened;
    await animationFrame();
}

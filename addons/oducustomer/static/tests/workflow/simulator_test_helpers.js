import { expect } from "@odoo/hoot";
import { click, edit, queryAll, queryFirst } from "@odoo/hoot-dom";
import { advanceTime, animationFrame, mockDate, mockTimeZone } from "@odoo/hoot-mock";
import {
    defineModels,
    fields,
    getService,
    models,
    mountWithCleanup,
    onRpc,
} from "@web/../tests/web_test_helpers";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import { WebClient } from "@web/webclient/webclient";

// The simulator is rendered by the workflow designer client action (`oducustomer.workflow`), which
// t-calls `oducustomer.WorkflowSimulation`; these suites open it the way a marketer does.
export const CAMPAIGN_ID = 7;

export class OducustomerCampaign extends models.Model {
    _name = "oducustomer.campaign";
}

export class OducustomerProfile extends models.Model {
    _name = "oducustomer.profile";

    name = fields.Char();
    email = fields.Char();
    external_id = fields.Char();
    subscribed = fields.Boolean();
}

export function defineSimulatorModels() {
    defineModels({ ...mailModels, OducustomerCampaign, OducustomerProfile });
}

export const PROFILES = [
    { id: 1, name: "Ada Lovelace", email: "ada@example.test", external_id: "C-1", subscribed: true },
    { id: 2, name: false, email: "grace@example.test", external_id: "C-2", subscribed: true },
    { id: 3, name: false, email: false, external_id: "C-3", subscribed: false },
    { id: 4, name: "Alan Turing", email: false, external_id: "C-4", subscribed: false },
];

/** One step as returned by `oducustomer.campaign.workflow_graph` for a draft campaign. */
export function graphNode(id, kind, name, outputs, extra = {}) {
    return {
        id, kind, name, outputs, sequence: id * 10,
        exited_count: null, exit_reasons: null, waiting_count: null,
        email_stats: null, conversion_goal: null, email_tracking: null,
        passed_contacts: 0, passed_counts: null, locked_ports: [], port_labels: {},
        ...extra,
    };
}

/**
 * Email 11 -> branch 12 (yes: email 13, no: wait 14); 13 and 14 finish.
 * `false` targets mean Finish, as in the server payload.
 */
export function workflowGraph(overrides = {}) {
    return {
        name: "Welcome journey",
        draft: true,
        trigger: "event",
        trigger_event: "order_paid",
        refreshed_at: false,
        view_id: 1,
        outcome_view_id: 2,
        nodes: [
            graphNode(11, "email", "Welcome", { next: 12 }),
            graphNode(12, "branch", "Has plan?", { yes: 13, no: 14 }),
            graphNode(13, "email", "Offer", { next: false }),
            graphNode(14, "wait", "Cool down", { next: false }),
        ],
        ...overrides,
    };
}

/** A `workflow_simulate` result following email -> branch(yes) -> email -> Finish. */
export function finishedResult(overrides = {}) {
    return {
        status: "done",
        reason: "Reached Finish.",
        warnings: ["Entry is assumed."],
        steps: [
            {
                step_id: 11, kind: "email", label: "Welcome", outcome: "accepted", port: "next",
                at: "2026-12-16 10:00:00", until: "2026-12-16 10:00:00",
                reason: "SMTP accepted", details: [], subject: "Hello Ada", preview: "Hi Ada, welcome aboard.",
            },
            {
                step_id: 12, kind: "branch", label: "Branch", outcome: "yes", port: "yes",
                at: "2026-12-16 10:00:00", until: "2026-12-16 10:30:00",
                reason: "Condition met", details: ["plan = pro", "orders ≥ 2"],
            },
            {
                step_id: 13, kind: "email", label: "Offer", outcome: "accepted", port: "next",
                at: "2026-12-16 10:30:00", until: "2026-12-16 10:30:00",
                reason: "SMTP accepted", details: [],
            },
        ],
        ...overrides,
    };
}

/** Opens the designer for campaign 7 and enters simulation mode. */
export async function openSimulator({ graph = workflowGraph(), profiles = PROFILES } = {}) {
    mockDate("2026-12-16 10:00:00", 0);
    mockTimeZone(0);
    OducustomerProfile._records = profiles.map((p) => ({ ...p }));
    onRpc("oducustomer.campaign", "workflow_graph", ({ args }) => {
        expect.step(["workflow_graph", args]);
        return graph;
    });
    await mountWithCleanup(WebClient);
    await getService("action").doAction({
        type: "ir.actions.client",
        tag: "oducustomer.workflow",
        params: { campaign_id: CAMPAIGN_ID },
    });
    await animationFrame();
    expect.verifySteps([["workflow_graph", [[CAMPAIGN_ID]]]]);
    await click(".o_oc_tools .btn-primary:contains(Simulate)");
    await animationFrame();
}

/** Types in the contact combobox and lets the 180 ms search debounce fire. */
export async function searchContact(text) {
    await click("#oc-sim-contact");
    await edit(text, { confirm: false });
    await advanceTime(180);
    await animationFrame();
}

export async function chooseContact(text, index = 0) {
    await searchContact(text);
    await click(`.o_oc_sim_matches .o_oc_sim_person:eq(${index})`);
    await animationFrame();
}

/**
 * Sets a value the way the browser does once the user finished typing. Hoot's `edit` types
 * character by character, which `datetime-local` and `number` inputs sanitize on every step
 * (e.g. "1." or "-" become ""), so the final value is assigned and one `input` event dispatched.
 */
export async function setValue(selector, value) {
    const input = queryFirst(selector);
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await animationFrame();
}

export function setStart(value) {
    return setValue("#oc-sim-start", value);
}

/** Layout-independent text of every element matching the selector. */
export function texts(selector) {
    return queryAll(selector).map((el) => el.textContent.replace(/\s+/g, " ").trim());
}

/** Records each `workflow_simulate` call (`expect.step`) and answers with `result` (or its return value). */
export function mockSimulate(result) {
    onRpc("oducustomer.campaign", "workflow_simulate", ({ args }) => {
        expect.step(["workflow_simulate", args]);
        return typeof result === "function" ? result(args) : result;
    });
}

/** A pending promise the test settles itself (`resolve`/`reject`), to control server timing. */
export function deferred() {
    const { promise, resolve, reject } = Promise.withResolvers();
    return Object.assign(promise, { resolve, reject });
}

export const runButton = ".o_oc_sim_panel footer .btn-primary";

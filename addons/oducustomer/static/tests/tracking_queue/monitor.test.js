import { expect, test } from "@odoo/hoot";
import { click, queryAll, queryAllTexts } from "@odoo/hoot-dom";
import { advanceTime, animationFrame, mockDate, mockTimeZone } from "@odoo/hoot-mock";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import {
    defineModels,
    destroyApp,
    fields,
    makeServerError,
    mockService,
    models,
    mountView,
    onRpc,
} from "@web/../tests/web_test_helpers";

class OducustomerServiceConfig extends models.Model {
    _name = "oducustomer.service.config";

    name = fields.Char();
    public_url = fields.Char();

    _records = [{ id: 1, name: "Email service", public_url: "https://tracking.example.com" }];
}

class OducustomerTrackingQueue extends models.Model {
    _name = "oducustomer.tracking.queue";

    pending_events = fields.Float();
    oldest_age_seconds = fields.Integer();
    confirmed_per_minute = fields.Float();
    has_processing_metrics = fields.Boolean();
    ingress_metrics = fields.Json();
    retry_waiting = fields.Integer();
    retry_exhausted = fields.Integer();
    retries_reported_at = fields.Datetime();
    reported_at = fields.Datetime();
    stale = fields.Boolean();
}

defineModels({ ...mailModels, OducustomerServiceConfig, OducustomerTrackingQueue });

// The widget sits on the "Email service" settings form.
const arch = /* xml */ `
    <form create="0" delete="0">
        <widget name="oducustomer_tracking_queue"/>
        <field name="public_url"/>
    </form>`;

const monitor = ".o_oc_queue_monitor";
const QUEUE_FIELDS = [
    "reported_at",
    "pending_events",
    "stale",
    "has_processing_metrics",
    "oldest_age_seconds",
    "confirmed_per_minute",
    "ingress_metrics",
    "retry_waiting",
    "retry_exhausted",
    "retries_reported_at",
];

/** A fresh report of the service (values as the Python model stores them). */
function report(values = {}) {
    return {
        id: 1,
        reported_at: "2026-12-16 09:59:30",
        pending_events: 12,
        stale: false,
        has_processing_metrics: true,
        oldest_age_seconds: 45,
        confirmed_per_minute: 1300,
        ingress_metrics: {
            events: { pending: 3, age: 125, confirmed: 40 },
            purchases: { pending: 0, age: null, confirmed: 2 },
        },
        retry_waiting: 4,
        retry_exhausted: 1234,
        retries_reported_at: "2026-12-16 09:58:00",
        ...values,
    };
}

/**
 * Serves the queue snapshot through `search_read` and the delivery read access through
 * `has_access`; `server.snapshot` / `server.canRead` may be changed between polls.
 */
function mockQueue({ snapshot = report(), canRead = true } = {}) {
    const server = { snapshot, canRead };
    onRpc("oducustomer.tracking.queue", "search_read", ({ kwargs }) => {
        expect.step("search_read");
        expect(kwargs.domain).toEqual([]);
        expect(kwargs.fields).toEqual(QUEUE_FIELDS);
        expect(kwargs.limit).toBe(1);
        if (server.snapshot instanceof Error) {
            throw server.snapshot;
        }
        return server.snapshot ? [server.snapshot] : [];
    });
    onRpc("has_access", ({ model, args }) => {
        expect.step(`has_access ${model} ${args[1]}`);
        return server.canRead;
    });
    return server;
}

async function mountMonitor() {
    mockDate("2026-12-16 10:00:00", 0);
    mockTimeZone(0);
    await mountView({ type: "form", resModel: "oducustomer.service.config", resId: 1, arch });
    await animationFrame();
}

/** Visible texts with line breaks between block elements collapsed to single spaces. */
function texts(selector, options) {
    return queryAllTexts(selector, options).map((text) => text.replace(/\s+/g, " "));
}

/** Rows of the queue table as lists of cell texts. */
function tableRows() {
    return queryAll(`${monitor} tbody tr`).map((tr) => texts(":scope > *", { root: tr }));
}

function statusLines() {
    return texts(`${monitor} > div:not(.border-top)`);
}

function retryTexts() {
    return texts(`${monitor} .border-top dl > div`);
}

test("shows every queue with its backlog, age and throughput", async () => {
    mockQueue();
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    expect(`${monitor} h2`).toHaveText("Service queues");
    expect(queryAllTexts(`${monitor} thead th`)).toEqual([
        "Queue",
        "Waiting",
        "Oldest waiting",
        "Confirmed in last minute",
    ]);
    expect(tableRows()).toEqual([
        ["Opens and clicks", "12", "45 s", "1,300"],
        ["Incoming events", "3", "2 min 5 s", "40"],
        // An empty queue has no oldest event, whatever the age value.
        ["Purchases Included in incoming events", "0", "Queue empty", "2"],
    ]);
    expect(`${monitor} tbody small`).toHaveText("Included in incoming events");
    expect(statusLines()).toEqual(["Last service report 12/16/2026 09:59:30"]);
    expect(`${monitor} .text-warning`).toHaveCount(0);
});

test("links each SMTP retry counter to the matching deliveries", async () => {
    mockQueue();
    onRpc("oducustomer.tracking.queue", "action_retry_deliveries", ({ args }) => {
        expect.step(["action_retry_deliveries", args]);
        return { type: "ir.actions.act_window", name: `Delivery log — ${args[1]}` };
    });
    mockService("action", {
        doAction(action) {
            expect.step(["doAction", action.name]);
        },
    });
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    expect(`${monitor} h3`).toHaveText("SMTP retries");
    expect(retryTexts()).toEqual(["Waiting to retry 4", "Retries exhausted (all time) 1,234"]);
    const buttons = `${monitor} dd button`;
    expect(buttons).toHaveCount(2);
    expect(`${buttons}:eq(0)`).toHaveAttribute("aria-label", "Waiting to retry (4)");
    expect(`${buttons}:eq(1)`).toHaveAttribute("aria-label", "Retries exhausted (all time) (1,234)");
    expect(`${monitor} .border-top small`).toHaveText("Last retry count 12/16/2026 09:58:00");

    await click(`${buttons}:eq(0)`);
    await animationFrame();
    expect.verifySteps([
        ["action_retry_deliveries", [[1], "waiting"]],
        ["doAction", "Delivery log — waiting"],
    ]);

    await click(`${buttons}:eq(1)`);
    await animationFrame();
    expect.verifySteps([
        ["action_retry_deliveries", [[1], "exhausted"]],
        ["doAction", "Delivery log — exhausted"],
    ]);
});

test("shows retry counts without links to users who cannot read deliveries", async () => {
    mockQueue({ canRead: false });
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    expect(`${monitor} dd button`).toHaveCount(0);
    expect(retryTexts()).toEqual(["Waiting to retry 4", "Retries exhausted (all time) 1,234"]);
    expect(`${monitor} .border-top small`).toHaveText("Last retry count 12/16/2026 09:58:00");
});

test("marks unreported metrics as unavailable and formats long waits in hours", async () => {
    mockQueue({
        snapshot: report({
            pending_events: 7,
            has_processing_metrics: false,
            oldest_age_seconds: 0,
            confirmed_per_minute: 0,
            ingress_metrics: {
                events: { pending: 2, age: 3725, confirmed: 0 },
                purchases: { pending: 1, age: 59, confirmed: 0 },
            },
        }),
    });
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    expect(tableRows()).toEqual([
        // Without processing metrics the age and throughput of opens and clicks are unknown.
        ["Opens and clicks", "7", "Unavailable", "Unavailable"],
        ["Incoming events", "2", "1 h 2 min", "0"],
        ["Purchases Included in incoming events", "1", "59 s", "0"],
    ]);
});

test("shows incoming queues as unavailable until the service reports them", async () => {
    mockQueue({ snapshot: report({ pending_events: 0, ingress_metrics: false }) });
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    expect(tableRows()).toEqual([
        ["Opens and clicks", "0", "Queue empty", "1,300"],
        ["Incoming events", "Unavailable", "Unavailable", "Unavailable"],
        ["Purchases Included in incoming events", "Unavailable", "Unavailable", "Unavailable"],
    ]);
});

test("waits for the first service report and its retry count", async () => {
    mockQueue({
        snapshot: report({
            reported_at: false,
            retries_reported_at: false,
            retry_waiting: 0,
            retry_exhausted: 0,
        }),
    });
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    expect(`${monitor} table`).toHaveCount(0);
    expect(statusLines()).toEqual(["Waiting for the first service report."]);
    expect(`${monitor} dd button`).toHaveCount(0);
    // Counters without a retry report are unknown, not zero.
    expect(retryTexts()).toEqual(["Waiting to retry Unavailable", "Retries exhausted (all time) Unavailable"]);
    expect(`${monitor} .border-top small`).toHaveCount(0);
});

test("says it is loading until the first snapshot arrives", async () => {
    const searchRead = Promise.withResolvers();
    onRpc("oducustomer.tracking.queue", "search_read", () => searchRead.promise);
    onRpc("has_access", () => true);
    await mountMonitor();

    expect(statusLines()).toEqual(["Loading queue status…"]);
    expect(retryTexts()).toEqual(["Waiting to retry Unavailable", "Retries exhausted (all time) Unavailable"]);

    searchRead.resolve([report()]);
    await animationFrame();
    expect(statusLines()).toEqual(["Last service report 12/16/2026 09:59:30"]);
});

test("keeps the last values and warns when the service report is overdue", async () => {
    mockQueue({ snapshot: report({ stale: true }) });
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    expect(`${monitor} tbody tr`).toHaveCount(3);
    expect(statusLines()).toEqual([
        "Last service report 12/16/2026 09:59:30",
        "Service report is overdue. Showing the last known values.",
    ]);
    expect(`${monitor} .text-warning`).toHaveText(
        "Service report is overdue. Showing the last known values."
    );
});

test("refreshes the snapshot every ten seconds", async () => {
    const server = mockQueue();
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);
    expect(`${monitor} tbody tr:eq(0) td:eq(0)`).toHaveText("12");

    server.snapshot = report({
        reported_at: "2026-12-16 10:00:05",
        pending_events: 0,
        retry_waiting: 2,
        retries_reported_at: "2026-12-16 10:00:01",
    });
    await advanceTime(9000);
    await animationFrame();
    expect.verifySteps([]);
    expect(`${monitor} tbody tr:eq(0) td:eq(0)`).toHaveText("12");

    await advanceTime(1000);
    await animationFrame();
    // The access right is cached by the user service and not asked again.
    expect.verifySteps(["search_read"]);
    expect(queryAllTexts(`${monitor} tbody tr:eq(0) td`)).toEqual(["0", "Queue empty", "1,300"]);
    expect(statusLines()).toEqual(["Last service report 12/16/2026 10:00:05"]);
    expect(retryTexts()).toEqual(["Waiting to retry 2", "Retries exhausted (all time) 1,234"]);
    expect(`${monitor} .border-top small`).toHaveText("Last retry count 12/16/2026 10:00:01");

    await advanceTime(10000);
    await animationFrame();
    expect.verifySteps(["search_read"]);
});

test("warns when a refresh fails and recovers on the next successful poll", async () => {
    const server = mockQueue();
    await mountMonitor();
    expect.verifySteps(["search_read", "has_access oducustomer.delivery read"]);

    server.snapshot = makeServerError({ message: "Access denied" });
    await advanceTime(10000);
    await animationFrame();
    expect.verifySteps(["search_read"]);
    // The last values stay visible under the warning, which wins over other status lines.
    expect(`${monitor} tbody tr`).toHaveCount(3);
    expect(statusLines()).toEqual([
        "Last service report 12/16/2026 09:59:30",
        "Queue status could not be refreshed.",
    ]);

    server.snapshot = report({ stale: true });
    await advanceTime(10000);
    await animationFrame();
    expect.verifySteps(["search_read"]);
    expect(statusLines()).toEqual([
        "Last service report 12/16/2026 09:59:30",
        "Service report is overdue. Showing the last known values.",
    ]);
});

test("warns when the very first refresh fails", async () => {
    const server = mockQueue();
    server.snapshot = makeServerError({ message: "Access denied" });
    await mountMonitor();
    expect.verifySteps(["search_read"]);

    expect(`${monitor} table`).toHaveCount(0);
    expect(statusLines()).toEqual(["Queue status could not be refreshed."]);
    expect(retryTexts()).toEqual(["Waiting to retry Unavailable", "Retries exhausted (all time) Unavailable"]);
});

test("stops polling once the form is closed during a refresh", async () => {
    const access = Promise.withResolvers();
    onRpc("oducustomer.tracking.queue", "search_read", () => {
        expect.step("search_read");
        return [report()];
    });
    onRpc("has_access", () => access.promise);
    await mountMonitor();
    expect.verifySteps(["search_read"]);

    // The form is left while the access check of the first refresh is still running.
    destroyApp();
    access.resolve(true);
    await animationFrame();
    await advanceTime(30000);
    await animationFrame();
    expect.verifySteps([]);
});

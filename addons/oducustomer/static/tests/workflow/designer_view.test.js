import { after, expect, test } from "@odoo/hoot";
import { click, queryAttribute, queryFirst } from "@odoo/hoot-dom";
import { advanceTime, animationFrame } from "@odoo/hoot-mock";
import { contains, getService, useTestClientAction } from "@web/../tests/web_test_helpers";

import {
    CAMPAIGN,
    defineDesignerModels,
    draftGraph,
    graph,
    liveGraph,
    mountDesigner,
    serveGraphs,
    step,
} from "./designer_test_helpers";

defineDesignerModels();

const loaded = `workflow_graph [[${CAMPAIGN}]]`;
const zoomValue = ".o_oc_zoom_value";
const zoomIn = "button[aria-label='Zoom in']";
const zoomOut = "button[aria-label='Zoom out']";
const fit = ".o_oc_zoom button:contains(Fit to width)";
const canvasZoom = () => parseFloat(queryAttribute(".o_oc_canvas", "style").match(/zoom: ?([\d.]+)/)[1]);

function hold(answer) {
    const { promise, resolve } = Promise.withResolvers();
    return { answer: () => promise.then(() => answer), release: resolve };
}

test("zooms through the fixed levels and back to 100%", async () => {
    serveGraphs(draftGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);

    expect(zoomValue).toHaveText("100%");
    expect(canvasZoom()).toBe(1);
    expect(fit).toHaveAttribute("aria-pressed", "false");

    const levels = [];
    for (let i = 0; i < 3; i++) {
        await contains(zoomIn).click();
        levels.push(queryFirst(zoomValue).textContent);
    }
    expect(levels).toEqual(["125%", "150%", "200%"]);
    expect(canvasZoom()).toBe(2);
    expect(zoomIn).not.toBeEnabled();
    expect(zoomOut).toBeEnabled();

    await contains(zoomValue).click();
    expect(zoomValue).toHaveText("100%");

    levels.length = 0;
    for (let i = 0; i < 3; i++) {
        await contains(zoomOut).click();
        levels.push(queryFirst(zoomValue).textContent);
    }
    expect(levels).toEqual(["75%", "50%", "25%"]);
    expect(canvasZoom()).toBe(0.25);
    expect(zoomOut).not.toBeEnabled();
    expect(zoomIn).toBeEnabled();
});

test("fits a wide workflow to the width of the viewport", async () => {
    // Nine paths with long names make a 2160px wide card (each port capped at 240px).
    const labels = Object.fromEntries(
        Array.from({ length: 8 }, (_, i) => [`route_${i + 1}`, `Customers in loyalty tier ${i + 1}`])
    );
    serveGraphs(graph({
        nodes: [
            step({
                id: 51, kind: "split", name: "Loyalty tiers", port_labels: labels,
                outputs: { ...Object.fromEntries(Object.keys(labels).map((port) => [port, 52])), otherwise: 52 },
            }),
            step({ id: 52, kind: "email", name: "Thank you", outputs: { next: false } }),
        ],
    }));
    await mountDesigner();
    expect.verifySteps([loaded]);

    expect(queryAttribute(".o_oc_canvas", "style")).toMatch(/width: ?2210px/);
    await contains(fit).click();
    await animationFrame();
    await animationFrame();

    const scale = Math.min(1, queryFirst(".o_oc_scroll").clientWidth / 2210);
    expect(scale).toBeLessThan(1);
    expect(fit).toHaveAttribute("aria-pressed", "true");
    expect(fit).toHaveClass("active");
    expect(zoomValue).toHaveText(`${Math.round(scale * 100)}%`);
    expect(canvasZoom()).toBeCloseTo(scale, { margin: 0.0001 });

    // The zoom buttons continue from the fitted scale.
    const next = [0.25, 0.5, 0.75, 1].find((level) => level > scale);
    await contains(zoomIn).click();
    expect(zoomValue).toHaveText(`${next * 100}%`);
    expect(fit).toHaveAttribute("aria-pressed", "false");
});

test("never enlarges a workflow narrower than the viewport when fitting it", async () => {
    serveGraphs(draftGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);

    await click(fit);
    await animationFrame();
    expect(fit).toHaveAttribute("aria-pressed", "true");
    expect(zoomValue).toHaveText("100%");
    expect(canvasZoom()).toBe(1);
    expect(zoomIn).toBeEnabled();
});

test("refreshes the counts every 10 seconds until statistics exist, then every minute", async () => {
    const preparing = liveGraph({
        refreshed_at: false,
        nodes: liveGraph().nodes.map((n) => ({ ...n, waiting_count: null })),
    });
    serveGraphs(preparing, preparing, liveGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);
    expect(".o_oc_waiting:first").toHaveText("— waiting");

    // Mounting already took a few animation frames of the mocked clock.
    await advanceTime(9000);
    expect.verifySteps([]);
    await advanceTime(1000);
    await animationFrame();
    expect.verifySteps([loaded]);
    expect(".o_oc_waiting:first").toHaveText("— waiting");

    // Still preparing: the next refresh comes 10 seconds later again.
    await advanceTime(9000);
    expect.verifySteps([]);
    await advanceTime(1000);
    await animationFrame();
    expect.verifySteps([loaded]);
    expect(".o_oc_waiting:first").toHaveText("4 waiting");

    await advanceTime(59000);
    expect.verifySteps([]);
    await advanceTime(1000);
    expect.verifySteps([loaded]);
});

test("does not refresh a draft automatically", async () => {
    serveGraphs(draftGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);

    await advanceTime(120000);
    expect.verifySteps([]);
});

test("waits for the tab to be visible again before refreshing", async () => {
    serveGraphs(liveGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);

    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    after(() => delete document.visibilityState);
    await advanceTime(120000);
    expect.verifySteps([]);

    delete document.visibilityState;
    await advanceTime(60000);
    expect.verifySteps([loaded]);
});

test("keeps the last counts on screen when a refresh fails", async () => {
    const later = liveGraph();
    later.nodes[0].waiting_count = 5;
    let call = 0;
    serveGraphs(liveGraph(), () => {
        if (call++ === 0) {
            throw new Error("Server unreachable");
        }
        return later;
    });
    await mountDesigner();
    expect.verifySteps([loaded]);

    await advanceTime(60000);
    await animationFrame();
    expect.verifySteps([loaded]);
    expect(".o_oc_waiting:first").toHaveText("4 waiting");

    // The next refresh is still scheduled.
    await advanceTime(60000);
    await animationFrame();
    expect.verifySteps([loaded]);
    expect(".o_oc_waiting:first").toHaveText("5 waiting");
});

test("merges a manual refresh with one already in progress", async () => {
    const refresh = hold(liveGraph({ refreshed_at: "2026-12-16 11:00:00" }));
    serveGraphs(liveGraph(), refresh.answer);
    await mountDesigner();
    expect.verifySteps([loaded]);

    await click(".o_oc_tools button:contains(Refresh counts)");
    await click(".o_oc_tools button:contains(Refresh counts)");
    await animationFrame();
    expect.verifySteps([loaded]);

    refresh.release();
    await animationFrame();
    expect(".o_oc_tools .text-muted").toHaveText(/^Statistics updated 12\/16\/2026/);

    // Once settled, a new refresh queries the server again.
    await contains(".o_oc_tools button:contains(Refresh counts)").click();
    expect.verifySteps([loaded]);
});

test("stops refreshing when the designer is left during a refresh", async () => {
    const refresh = hold(liveGraph());
    serveGraphs(liveGraph(), refresh.answer);
    await mountDesigner();
    expect.verifySteps([loaded]);

    await advanceTime(60000);
    expect.verifySteps([loaded]);
    await getService("action").doAction(useTestClientAction());
    expect(".o_oc_designer").toHaveCount(0);

    refresh.release();
    await animationFrame();
    await advanceTime(600000);
    expect.verifySteps([]);
    expect(".test_client_action").toHaveCount(1);
});

test("ignores the graph of a designer left before it was loaded", async () => {
    const first = hold(liveGraph());
    serveGraphs(first.answer);
    await mountDesigner({ pending: true });
    expect.verifySteps([loaded]);

    await getService("action").doAction(useTestClientAction());
    first.release();
    await animationFrame();
    await advanceTime(600000);
    expect.verifySteps([]);
    expect(".o_oc_designer").toHaveCount(0);
    expect(".test_client_action").toHaveCount(1);
});

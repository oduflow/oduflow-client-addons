import { expect, test } from "@odoo/hoot";
import { queryAllAttributes, queryAllProperties, queryAllTexts, queryAttribute } from "@odoo/hoot-dom";
import { advanceTime, animationFrame } from "@odoo/hoot-mock";
import { contains, onRpc } from "@web/../tests/web_test_helpers";

import {
    CAMPAIGN,
    defineDesignerModels,
    draftGraph,
    liveGraph,
    mountDesigner,
    serveGraphs,
} from "./designer_test_helpers";

defineDesignerModels();

const loaded = `workflow_graph [[${CAMPAIGN}]]`;
const node = (id) => `.o_oc_node[data-id='${id}']`;
const title = (id) => `${node(id)} .o_oc_title`;
const simulate = ".o_oc_tools button:contains(Simulate)";
const exit = ".o_oc_tools button:contains(Exit simulation)";
const fit = ".o_oc_zoom button:contains(Fit to width)";

test("simulates a draft in a separate layout and restores the zoom afterwards", async () => {
    serveGraphs(draftGraph());
    await mountDesigner();
    expect.verifySteps([loaded]);

    await contains("button[aria-label='Zoom in']").click();
    expect(".o_oc_zoom_value").toHaveText("125%");

    await contains(simulate).click();
    expect(".o_oc_tools h2").toHaveText("Workflow simulator");
    expect(".o_oc_designer").toHaveClass("o_oc_simulating");
    expect(".o_oc_tools button").toHaveText("Exit simulation");
    expect(".o_oc_safe_note").toHaveText("No emails or profile changes");
    expect(".o_oc_hint").toHaveCount(0);
    expect(".o_oc_sim_panel").toHaveCount(1);
    // The simulator starts fitted to the viewport.
    expect(fit).toHaveAttribute("aria-pressed", "true");
    // Paths keep their names but cannot be rewired, and steps are only selectable once simulated.
    expect(queryAllTexts(`${node(12)} .o_oc_ports button`)).toEqual(["Yes ↓", "No ↓"]);
    expect(queryAllProperties(".o_oc_ports button", "disabled").every(Boolean)).toBe(true);
    expect(queryAllProperties(".o_oc_title", "disabled")).toEqual([true, true, true, true]);
    expect(".o_oc_tools button:contains(Add email)").toHaveCount(0);

    await contains(exit).click();
    expect(".o_oc_tools h2").toHaveText("Workflow designer");
    expect(".o_oc_designer").not.toHaveClass("o_oc_simulating");
    expect(".o_oc_sim_panel").toHaveCount(0);
    expect(".o_oc_zoom_value").toHaveText("125%");
    expect(fit).toHaveAttribute("aria-pressed", "false");
    expect(".o_oc_hint").toHaveText("Select a step to edit it. Select an outgoing arrow to connect it.");
});

test("leaves live counts out of the simulation and pauses the automatic refresh", async () => {
    serveGraphs(liveGraph({ trigger: "object", object_trigger: "Contact · Record updated · city" }));
    await mountDesigner();
    expect.verifySteps([loaded]);
    expect(".o_oc_hint:contains(Contact · Record updated · city)").toHaveCount(1);

    await contains(simulate).click();
    expect(".o_oc_waiting, .o_oc_exited, .o_oc_email_stats, .o_oc_branch_count").toHaveCount(0);
    expect(".o_oc_hint").toHaveCount(0);
    // Ports show their names, translated fallbacks included, instead of the counts.
    expect(queryAllTexts(`${node(22)} .o_oc_ports button`)).toEqual(["Yes ↓", "No ↓"]);
    expect(queryAllTexts(`${node(23)} .o_oc_ports button`)).toEqual(["Holdout ↓", "Treatment ↓"]);
    // Compact draft-sized cards without the live rows.
    expect(queryAttribute(node(21), "style")).toMatch(/height: ?82px/);

    await advanceTime(120000);
    expect.verifySteps([]);

    await contains(exit).click();
    expect(`${node(21)} .o_oc_email_stats button`).toHaveCount(6);
    await advanceTime(60000);
    expect.verifySteps([loaded]);
});

test("jumps to a simulated step from its card", async () => {
    serveGraphs(draftGraph());
    onRpc("oducustomer.profile", "search_read", () => [
        { id: 5, name: "Ada Lovelace", email: "ada@example.com", external_id: "A-5", subscribed: true },
    ]);
    onRpc("oducustomer.campaign", "workflow_simulate", ({ args }) => {
        expect.step(["workflow_simulate", args[0], args[1]]);
        return {
            status: "done",
            reason: "",
            warnings: [],
            steps: [
                { step_id: 11, kind: "email", label: "Welcome", port: "next", at: "2026-12-16 10:00:00" },
                { step_id: 12, kind: "branch", label: "Opened?", port: "yes", at: "2026-12-16 10:00:00" },
                { step_id: 13, kind: "wait", label: "Wait a day", port: "next", at: "2026-12-17 10:00:00" },
            ],
        };
    });
    await mountDesigner();
    expect.verifySteps([loaded]);

    await contains(simulate).click();
    await contains("#oc-sim-contact").edit("ada", { confirm: false });
    await advanceTime(180);
    await contains(".o_oc_sim_person:contains(Ada Lovelace)").click();
    await contains(".o_oc_sim_panel button:contains(Run simulation)").click();
    expect.verifySteps([["workflow_simulate", [CAMPAIGN], 5]]);

    const position = ".o_oc_sim_panel strong[aria-live]";
    expect(position).toHaveText("1 / 3");
    // Simulated steps become selectable; Finish was reached but is not a step.
    expect(queryAllProperties(".o_oc_title", "disabled")).toEqual([false, false, false, true]);
    expect(queryAllAttributes(".o_oc_edges > path.o_oc_route", "class")).toEqual([
        "edge-next o_oc_route", "edge-yes o_oc_route", "edge-next o_oc_route",
    ]);

    await contains(title(13)).click();
    expect(position).toHaveText("3 / 3");
    expect(".o_oc_sim_step[aria-current=step]").toHaveText(/Wait a day/);

    await contains(title(11)).click();
    await animationFrame();
    expect(position).toHaveText("1 / 3");
    // Selecting a step during the simulation never opens the step form.
    expect(".modal").toHaveCount(0);
});

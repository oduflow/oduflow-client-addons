import { expect, test } from "@odoo/hoot";
import { queryAllTexts } from "@odoo/hoot-dom";
import { mountView } from "@web/../tests/web_test_helpers";

import {
    defineOducustomerModels,
    OducustomerBroadcast,
} from "@oducustomer/../tests/oducustomer_test_helpers";

defineOducustomerModels();

const arch = /* xml */ `
    <form>
        <field name="ranked_links" widget="oc_broadcast_links" nolabel="1"/>
    </form>`;

const widget = ".o_field_widget[name='ranked_links']";

async function mountBroadcast(ranked_links) {
    OducustomerBroadcast._records = [{ id: 1, name: "Spring launch", ranked_links }];
    await mountView({ type: "form", resModel: "oducustomer.broadcast", resId: 1, arch });
}

function links(count) {
    return Array.from({ length: count }, (_, index) => ({
        destination: `https://example.com/page-${index + 1}`,
        recipients: count - index,
        clicks: 2 * (count - index),
    }));
}

test("asks to wait while the service has not reported link statistics", async () => {
    await mountBroadcast(false);

    expect(`${widget} p`).toHaveCount(1);
    expect(`${widget} p`).toHaveText("Waiting for link statistics.");
    expect(`${widget} table`).toHaveCount(0);
});

test("reports that nothing was clicked when the ranking is empty", async () => {
    await mountBroadcast({ rows: [] });

    expect(`${widget} p`).toHaveCount(1);
    expect(`${widget} p`).toHaveText("No tracked clicks yet.");
    expect(`${widget} table`).toHaveCount(0);
});

test("lists every destination with its recipients and clicks in ranking order", async () => {
    await mountBroadcast({
        rows: [
            { destination: "https://example.com/pricing", recipients: 12, clicks: 30 },
            { destination: "https://example.com/docs?a=1&b=<2>", recipients: 4, clicks: 5 },
        ],
    });

    expect(queryAllTexts(`${widget} thead th`)).toEqual([
        "Destination URL",
        "Unique recipients",
        "Total clicks",
    ]);
    expect(`${widget} tbody tr`).toHaveCount(2);
    expect(queryAllTexts(`${widget} tbody tr:eq(0) td`)).toEqual([
        "https://example.com/pricing",
        "12",
        "30",
    ]);
    // The destination is rendered as text, so markup characters stay literal.
    expect(queryAllTexts(`${widget} tbody tr:eq(1) td`)).toEqual([
        "https://example.com/docs?a=1&b=<2>",
        "4",
        "5",
    ]);
    expect(`${widget} p`).toHaveCount(0);
});

test("explains the cut-off only when the ranking holds exactly 20 destinations", async () => {
    await mountBroadcast({ rows: links(20) });

    expect(`${widget} tbody tr`).toHaveCount(20);
    expect(`${widget} p`).toHaveText("Showing the top 20 destinations.");
});

test("does not mention a cut-off for a ranking shorter than 20 destinations", async () => {
    await mountBroadcast({ rows: links(19) });

    expect(`${widget} tbody tr`).toHaveCount(19);
    expect(`${widget} p`).toHaveCount(0);
});

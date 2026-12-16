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
        <field name="daily_ramp"/>
        <field name="daily_volume" widget="oc_broadcast_volume" nolabel="1"/>
    </form>`;

const widget = ".o_field_widget[name='daily_volume']";

async function mountBroadcast(values) {
    OducustomerBroadcast._records = [{ id: 1, name: "Spring launch", ...values }];
    await mountView({ type: "form", resModel: "oducustomer.broadcast", resId: 1, arch });
}

/** Inline bar widths of one table row, in metric order (authorized, accepted, refused). */
function barStyles(rowIndex) {
    return [".oc_authorized", ".oc_accepted", ".oc_refused"].map((bar) =>
        document
            .querySelector(`${widget} tbody tr:nth-child(${rowIndex + 1}) ${bar}`)
            .style.width
    );
}

test("asks to wait while the service has not reported send statistics", async () => {
    await mountBroadcast({ daily_volume: false });

    expect(`${widget} p`).toHaveText("Waiting for send statistics.");
    expect(`${widget} table`).toHaveCount(0);
});

test("asks to wait when the report has no daily rows yet", async () => {
    await mountBroadcast({ daily_volume: {} });

    expect(`${widget} p`).toHaveText("Waiting for send statistics.");
    expect(`${widget} table`).toHaveCount(0);
});

test("reports that nothing was authorized when the daily list is empty", async () => {
    await mountBroadcast({ daily_volume: { rows: [] } });

    expect(`${widget} p`).toHaveText("No emails authorized yet.");
    expect(`${widget} table`).toHaveCount(0);
});

test("shows daily counts with bars scaled to the busiest day, without ramp limits", async () => {
    await mountBroadcast({
        daily_ramp: false,
        daily_volume: {
            rows: [
                { day: "2026-12-16", authorized: 40, accepted: 30, refused: 10, new_emails: 40, daily_limit: 50 },
                { day: "2026-12-15", authorized: 20, accepted: 20, refused: 0, new_emails: 20, daily_limit: false },
            ],
        },
    });

    expect(`${widget} p`).toHaveCount(0);
    expect(queryAllTexts(`${widget} thead th`)).toEqual([
        "Day",
        "Authorized",
        "SMTP accepted",
        "With 4xx",
    ]);
    expect(`${widget} tbody tr`).toHaveCount(2);
    expect(queryAllTexts(`${widget} tbody tr:eq(0) > *`)).toEqual(["2026-12-16", "40", "30", "10"]);
    expect(queryAllTexts(`${widget} tbody tr:eq(1) > *`)).toEqual(["2026-12-15", "20", "20", "0"]);
    // 40 authorized on the busiest day is the 100 % reference for every bar.
    expect(barStyles(0)).toEqual(["100%", "75%", "25%"]);
    expect(barStyles(1)).toEqual(["50%", "50%", "0%"]);
});

test("adds new emails against the ramp limit when the daily ramp is on", async () => {
    await mountBroadcast({
        daily_ramp: true,
        daily_volume: {
            rows: [
                { day: "2026-12-16", authorized: 12, accepted: 9, refused: 3, new_emails: 8, daily_limit: 10 },
                { day: "2026-12-15", authorized: 6, accepted: 6, refused: 0, new_emails: 6, daily_limit: false },
            ],
        },
    });

    expect(queryAllTexts(`${widget} thead th`)).toEqual([
        "Day",
        "New / limit",
        "Authorized",
        "SMTP accepted",
        "With 4xx",
    ]);
    expect(queryAllTexts(`${widget} tbody tr:eq(0) > *`)).toEqual([
        "2026-12-16",
        "8 / 10",
        "12",
        "9",
        "3",
    ]);
    // A day without a recorded ramp limit shows a dash instead of the limit.
    expect(queryAllTexts(`${widget} tbody tr:eq(1) > *`)).toEqual([
        "2026-12-15",
        "6 / —",
        "6",
        "6",
        "0",
    ]);
});

test("keeps bars empty instead of dividing by zero when no email was authorized", async () => {
    await mountBroadcast({
        daily_volume: {
            rows: [{ day: "2026-12-16", authorized: 0, accepted: 0, refused: 0, new_emails: 0, daily_limit: 5 }],
        },
    });

    expect(queryAllTexts(`${widget} tbody tr:eq(0) > *`)).toEqual(["2026-12-16", "0", "0", "0"]);
    expect(barStyles(0)).toEqual(["0%", "0%", "0%"]);
});

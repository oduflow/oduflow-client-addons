import { expect, test } from "@odoo/hoot";
import { queryAll, queryAllAttributes, queryAllTexts } from "@odoo/hoot-dom";
import { mockTimeZone } from "@odoo/hoot-mock";
import { mountView } from "@web/../tests/web_test_helpers";

import {
    defineSegmentModels,
    OducustomerSegment,
    OducustomerSegmentSnapshot,
} from "./segment_test_helpers";

defineSegmentModels();

const arch = /* xml */ `
    <form>
        <field name="name"/>
        <widget name="oc_segment_trend"/>
        <field name="snapshot_ids">
            <list><field name="observed_at"/><field name="members"/><field name="subscribers"/></list>
        </field>
    </form>`;

const trend = ".o_widget_oc_segment_trend";
const bars = `${trend} .flex-fill`;

async function mountSegment(snapshots) {
    mockTimeZone(0);
    OducustomerSegmentSnapshot._records = snapshots.map((snapshot, index) => ({
        id: index + 1,
        segment_id: 1,
        ...snapshot,
    }));
    OducustomerSegment._records = [
        { id: 1, name: "Buyers", snapshot_ids: snapshots.map((_, index) => index + 1) },
    ];
    await mountView({ type: "form", resModel: "oducustomer.segment", resId: 1, arch });
}

test("plots the loaded observations oldest first, scaled to the largest audience", async () => {
    // Loaded newest first (the snapshot list order); the chart reads left to right in time.
    await mountSegment([
        { observed_at: "2026-12-16 10:00:00", members: 200, subscribers: 50 },
        { observed_at: "2026-12-08 10:00:00", members: 0, subscribers: 0 },
        { observed_at: "2026-12-01 10:00:00", members: 100, subscribers: 100 },
    ]);

    expect(`${trend} strong`).toHaveText("Audience over time");
    expect(queryAllTexts(`${trend} .d-flex.gap-3 span`)).toEqual([
        "Subscribed members",
        "Other members",
    ]);
    expect(queryAllAttributes(bars, "title")).toEqual([
        "12/01/2026 10:00:00 · 100 / 100",
        "12/08/2026 10:00:00 · 0 / 0",
        "12/16/2026 10:00:00 · 50 / 200",
    ]);
    // Bar height is relative to the peak (200); an empty observation keeps a 1% sliver.
    expect(queryAll(`${bars} > .bg-secondary`).map((el) => el.style.height)).toEqual([
        "50%",
        "1%",
        "100%",
    ]);
    // The subscribed share fills each bar; nobody subscribed in an empty audience.
    expect(queryAll(`${bars} .bg-primary`).map((el) => el.style.height)).toEqual([
        "100%",
        "0%",
        "25%",
    ]);
    expect(queryAllTexts(`${trend} .small.text-muted span`)).toEqual([
        "12/01/2026 10:00:00",
        "12/16/2026 10:00:00",
    ]);
});

test("labels a single observation once and keeps an empty audience visible", async () => {
    await mountSegment([{ observed_at: "2026-12-16 10:00:00", members: 0, subscribers: 0 }]);

    expect(bars).toHaveCount(1);
    expect(bars).toHaveAttribute("title", "12/16/2026 10:00:00 · 0 / 0");
    expect(queryAll(`${bars} > .bg-secondary`).map((el) => el.style.height)).toEqual(["1%"]);
    expect(queryAllTexts(`${trend} .small.text-muted span`)).toEqual(["12/16/2026 10:00:00"]);
});

test("draws nothing before the first observation", async () => {
    await mountSegment([]);

    expect(trend).toHaveCount(1);
    expect(`${trend} *`).toHaveCount(0);
    expect(trend).toHaveText("");
});

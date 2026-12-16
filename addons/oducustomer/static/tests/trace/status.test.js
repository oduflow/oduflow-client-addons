import { expect, test } from "@odoo/hoot";
import { click } from "@odoo/hoot-dom";
import { advanceTime, animationFrame, mockDate, mockTimeZone } from "@odoo/hoot-mock";
import { mountView } from "@web/../tests/web_test_helpers";

import {
    defineOducustomerModels,
    OducustomerProfile,
} from "@oducustomer/../tests/oducustomer_test_helpers";

defineOducustomerModels();

const arch = /* xml */ `
    <form>
        <field name="trace_enabled"/>
        <field name="trace_until" widget="oducustomer_trace_status" readonly="1"/>
    </form>`;

const status = ".o_field_widget[name='trace_until'] [role='status']";

async function mountProfile(values) {
    // 2026-12-16 10:00:00 UTC, browser in UTC so the formatted end time is predictable
    mockDate("2026-12-16 10:00:00", 0);
    mockTimeZone(0);
    OducustomerProfile._records = [{ id: 1, email: "ada@example.com", ...values }];
    await mountView({ type: "form", resModel: "oducustomer.profile", resId: 1, arch });
}

test("shows that continuous tracing ignores the end date", async () => {
    await mountProfile({ trace_enabled: true, trace_until: "2026-12-16 10:30:00" });

    expect(status).toHaveText("On continuously");
});

test("shows the end of timed tracing and switches off once it is reached", async () => {
    await mountProfile({ trace_enabled: false, trace_until: "2026-12-16 10:30:00" });

    expect(status).toHaveText("Until 12/16/2026 10:30:00");

    await advanceTime(29 * 60 * 1000);
    await animationFrame();
    expect(status).toHaveText("Until 12/16/2026 10:30:00");

    await advanceTime(60 * 1000);
    await animationFrame();
    expect(status).toHaveText("Off");
});

test("is off when the end date has already passed", async () => {
    await mountProfile({ trace_enabled: false, trace_until: "2026-12-16 09:59:59" });

    expect(status).toHaveText("Off");
});

test("is off when tracing is neither continuous nor timed", async () => {
    await mountProfile({ trace_enabled: false, trace_until: false });

    expect(status).toHaveText("Off");
});

test("follows the continuous-tracing checkbox of the same record", async () => {
    await mountProfile({ trace_enabled: false, trace_until: "2026-12-16 10:30:00" });
    expect(status).toHaveText("Until 12/16/2026 10:30:00");

    await click(".o_field_widget[name='trace_enabled'] input");
    await animationFrame();
    expect(status).toHaveText("On continuously");

    await click(".o_field_widget[name='trace_enabled'] input");
    await animationFrame();
    expect(status).toHaveText("Until 12/16/2026 10:30:00");
});

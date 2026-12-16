import { mailModels } from "@mail/../tests/mail_test_helpers";
import { defineModels, fields, models } from "@web/../tests/web_test_helpers";

/**
 * Mock-server models shared by the OduCustomer Hoot suites. Each class mirrors
 * only the fields the client components read; add fields here when another
 * suite needs them, and keep per-test `_records` in the test files.
 */
export class OducustomerBroadcast extends models.Model {
    _name = "oducustomer.broadcast";

    name = fields.Char();
    daily_ramp = fields.Boolean({ string: "Gradually increase daily volume" });
    track_engagement = fields.Boolean({ string: "Track opens and clicks" });
    ranked_links = fields.Json({ string: "Most-clicked links" });
    daily_volume = fields.Json({ string: "Daily send volume (UTC)" });
}

export class OducustomerProfile extends models.Model {
    _name = "oducustomer.profile";

    email = fields.Char();
    trace_enabled = fields.Boolean({ string: "Trace contact" });
    trace_until = fields.Datetime({ string: "Trace until" });
}

export const oducustomerModels = {
    ...mailModels,
    OducustomerBroadcast,
    OducustomerProfile,
};

/**
 * Registers the shared models (and the mail models the backend services need)
 * for the calling test file. Call it once at the top level of a `*.test.js`.
 */
export function defineOducustomerModels() {
    return defineModels(oducustomerModels);
}

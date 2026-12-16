import { mailModels } from "@mail/../tests/mail_test_helpers";
import { defineModels, fields, models } from "@web/../tests/web_test_helpers";

/**
 * Mock-server models for the segment editor suites (smart rules and size trend).
 * Only the fields the widgets read are declared; per-test `_records` stay in the
 * test files.
 */
export class OducustomerSegment extends models.Model {
    _name = "oducustomer.segment";

    name = fields.Char();
    smart_rules = fields.Json({ string: "Smart rules" });
    snapshot_ids = fields.One2many({
        relation: "oducustomer.segment.snapshot",
        relation_field: "segment_id",
    });
}

export class OducustomerSegmentSnapshot extends models.Model {
    _name = "oducustomer.segment.snapshot";

    segment_id = fields.Many2one({ relation: "oducustomer.segment" });
    observed_at = fields.Datetime();
    members = fields.Integer();
    subscribers = fields.Integer({ string: "Subscribed members" });
}

export class OducustomerCampaign extends models.Model {
    _name = "oducustomer.campaign";

    name = fields.Char();
}

export class OducustomerDataIndex extends models.Model {
    _name = "oducustomer.data.index";

    kind = fields.Selection({
        selection: [
            ["attribute", "Profile attribute"],
            ["event", "Event"],
            ["property", "Event property"],
        ],
    });
    event_name = fields.Char();
    name = fields.Char();
    value_types = fields.Char();
    observations = fields.Integer();
}

export function defineSegmentModels() {
    return defineModels({
        ...mailModels,
        OducustomerSegment,
        OducustomerSegmentSnapshot,
        OducustomerCampaign,
        OducustomerDataIndex,
    });
}

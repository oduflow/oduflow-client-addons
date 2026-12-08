import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { ListController } from "@web/views/list/list_controller";
import { listView } from "@web/views/list/list_view";

class ExitContactList extends ListController {
    static template = "oducustomer.ExitContactList";

    async openReason(key) {
        const { campaign, step } = this.props.context.exit_summary;
        const action = await this.orm.call("oducustomer.campaign", "action_exit_journeys", [[campaign], step, key]);
        return this.actionService.doAction(action);
    }

    get summaryTime() {
        return _t("Updated %s", formatDateTime(deserializeDateTime(this.props.context.exit_summary.updated)));
    }
}

registry.category("views").add("oducustomer_exit_contacts", { ...listView, Controller: ExitContactList });

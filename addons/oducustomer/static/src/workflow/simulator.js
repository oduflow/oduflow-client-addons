import { proxy } from "@odoo/owl";
import { deserializeDateTime, formatDateTime, serializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";

const { DateTime } = luxon;

function jsonObject(text, label) {
    if (!text.trim()) {
        return {};
    }
    let parsed;
    try {
        parsed = JSON.parse(text);
    } catch {
        // Keep invalid user-entered data out of error reports.
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error(_t("Enter a JSON object in %s.", label));
    }
    return parsed;
}

function delay(minutes) {
    const n = Number(minutes);
    if (minutes === "" || !Number.isInteger(n) || n < 0 || n > 525600) {
        throw new Error(_t("Choose a delay between 0 and 525600 whole minutes."));
    }
    return n;
}

/** State is scoped to one designer. No persisted drafts, live counts or sending APIs. */
export class WorkflowSimulation {
    constructor(orm, campaign, viewport) {
        this.orm = orm;
        this.campaign = campaign;
        this.viewport = viewport;
        this.state = proxy({ layout: null, edges: {}, order: {} });
        this.request = this.searchId = this.eventId = this.linkRequest = 0;
    }

    get active() {
        return Boolean(this.state.layout);
    }

    open(layout) {
        const emails = layout.nodes.filter(n => n.kind === "email").map(n => ({
            id: n.id, label: (n.index + 1) + " · " + n.name,
            url: "", outcome: "accepted", minutes: 0,
        }));
        Object.assign(this.state, {
            layout, busy: false, error: "", query: "", matches: [], expanded: false, searching: false,
            profile: null, start: DateTime.local().toFormat("yyyy-MM-dd'T'HH:mm"),
            trigger: "", attributes: "", emails, events: [], links: null, loadingLinks: false,
        });
        this.edit();
    }

    edit() {
        this.pause();
        Object.assign(this.state, { result: null, cursor: 0, order: {}, edges: {}, error: "" });
    }

    close() {
        this.request++;
        this.linkRequest++;
        this.dismiss();
        this.edit();
        Object.assign(this.state, {
            layout: null, profile: null, emails: [], events: [], matches: [], query: "", trigger: "", attributes: "",
            links: null, loadingLinks: false,
        });
    }

    get zone() {
        return DateTime.local().zoneName;
    }

    get triggerLabel() {
        const graph = this.state.layout;
        return {
            event: _t("Trigger event data"),
            api: _t("Initial journey data"),
            form: _t("Signup source attributes"),
            object: _t("Source record fields"),
        }[graph.trigger];
    }

    get triggerExample() {
        return {
            event: '{"order_number": "SO001"}',
            api: '{"amount": 125}',
            form: '{"campaign_source": "summer"}',
            object: '{"id": 12, "amount_total": 50}',
        }[this.state.layout.trigger];
    }

    get outcomes() {
        return [
            ["accepted", _t("SMTP accepted")], ["open", _t("Opened")], ["click", _t("Clicked")],
            ["skipped", _t("Skipped")], ["failed", _t("Failed")], ["unknown", _t("Unconfirmed")],
        ];
    }

    async changeOutcome(mail, value) {
        mail.outcome = value;
        const s = this.state;
        if (value !== "click" || s.links || s.loadingLinks) {
            return;
        }
        // Suggestions are optional. A late response must never change this run's inputs.
        const request = ++this.linkRequest;
        s.loadingLinks = true;
        try {
            const links = await this.orm.call("oducustomer.campaign", "workflow_simulation_links", [[this.campaign]]);
            if (request === this.linkRequest) {
                s.links = links;
            }
        } catch {
            // Free text and the server-side default (first tracked link) remain available.
        } finally {
            if (request === this.linkRequest) {
                s.loadingLinks = false;
            }
        }
    }

    search(text) {
        this.dismiss();
        const generation = this.searchId;
        const term = text.trim();
        Object.assign(this.state, {
            query: text, error: "", expanded: true, searching: true, matches: [], highlight: 0,
        });
        this.searchTimer = setTimeout(async () => {
            try {
                const domain = term ? [
                    "|", "|", ["name", "ilike", term], ["email", "ilike", term], ["external_id", "ilike", term],
                ] : [];
                const rows = await this.orm.searchRead(
                    "oducustomer.profile", domain, ["name", "email", "external_id", "subscribed"],
                    { limit: 8, order: "id desc" }
                );
                if (generation === this.searchId) {
                    this.state.matches = rows;
                }
            } catch {
                if (generation === this.searchId) {
                    this.state.error = _t("Contact search failed. Try again.");
                }
            } finally {
                if (generation === this.searchId) {
                    this.state.searching = false;
                }
            }
        }, 180);
    }

    dismiss() {
        clearTimeout(this.searchTimer);
        this.searchId++;
        this.state.expanded = false;
    }

    keys(event) {
        const s = this.state;
        if (event.key === "Escape") {
            this.dismiss();
        } else if (event.key === "Enter") {
            if (s.expanded && s.matches[s.highlight]) {
                this.choose(s.matches[s.highlight]);
            }
        } else if (["ArrowDown", "ArrowUp"].includes(event.key)) {
            if (s.expanded && s.matches.length) {
                const n = s.matches.length;
                s.highlight = (s.highlight + (event.key === "ArrowDown" ? 1 : -1) + n) % n;
                this.panel()?.querySelector("#oc-sim-person-" + s.highlight)?.scrollIntoView({ block: "nearest" });
            } else if (!s.expanded) {
                this.search(s.query);
            }
        } else {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
    }

    choose(profile) {
        this.dismiss();
        this.state.profile = profile || null;
        this.state.query = "";
        this.state.matches = [];
        this.state.error = "";
    }

    addEvent() {
        if (this.state.events.length < 20) {
            this.state.events.push({ id: ++this.eventId, name: "", minutes: 30, payload: "" });
        }
    }

    options() {
        const s = this.state;
        const start = DateTime.fromISO(s.start);
        if (!start.isValid || start.toFormat("yyyy-MM-dd'T'HH:mm") !== s.start) {
            throw new Error(_t("Choose a valid local start time."));
        }
        const emails = {};
        for (const mail of s.emails) {
            if (mail.outcome !== "accepted") {
                const value = { outcome: mail.outcome };
                if (["open", "click"].includes(mail.outcome)) {
                    value.minutes = delay(mail.minutes);
                }
                if (mail.outcome === "click" && mail.url.trim()) {
                    value.url = mail.url.trim();
                }
                emails[mail.id] = value;
            }
        }
        return {
            start_at: serializeDateTime(start),
            attributes: jsonObject(s.attributes, _t("Contact attributes")),
            trigger: jsonObject(s.trigger, this.triggerLabel),
            events: s.events.map(e => {
                if (!e.name.trim()) {
                    throw new Error(_t("Give each simulated event a name."));
                }
                return { name: e.name.trim(), minutes: delay(e.minutes), payload: jsonObject(e.payload, e.name) };
            }),
            emails,
        };
    }

    async run() {
        const s = this.state;
        if (!this.active || s.busy || !s.profile) {
            return;
        }
        let options;
        try {
            options = this.options();
        } catch (error) {
            s.error = error.message;
            return;
        }
        const request = ++this.request;
        s.error = "";
        s.busy = true;
        try {
            const result = await this.orm.call("oducustomer.campaign", "workflow_simulate", [
                [this.campaign], s.profile.id, options,
            ]);
            if (request !== this.request) {
                return;
            }
            const nodes = new Map(s.layout.nodes.map(n => [n.id, n]));
            const order = {};
            const edges = {};
            for (const [index, item] of result.steps.entries()) {
                const node = nodes.get(item.step_id);
                if (!node) {
                    s.error = _t("The workflow changed. Reload the designer and try again.");
                    return;
                }
                item.port_labels = node.port_labels;
                order[item.step_id] = index;
                const route = node.outputs[item.port];
                const next = result.steps[index + 1];
                if (next && route !== next.step_id) {
                    s.error = _t("The workflow changed. Reload the designer and try again.");
                    return;
                }
                if (next || (!route && item.port && result.status === "done")) {
                    edges[item.step_id + item.port] = true;
                }
            }
            Object.assign(s, { result, order, edges });
            this.go(0);
        } catch (error) {
            if (request === this.request) {
                s.error = error.data?.message || _t("Simulation failed. Check the scenario and try again.");
            }
        } finally {
            if (request === this.request) {
                s.busy = false;
            }
        }
    }

    get status() {
        return {
            done: _t("Journey finished"), waiting: _t("Journey paused"),
            blocked: _t("Entry blocked"), exit: _t("Journey ended early"),
        }[this.state.result.status];
    }

    nodeClass(id) {
        const s = this.state;
        if (!s.result) {
            return "";
        }
        if (id === 0 && s.result.status === "done") {
            return " o_oc_route";
        }
        if (s.order[id] === undefined) {
            return " o_oc_unused";
        }
        return s.order[id] === s.cursor ? " o_oc_route o_oc_focus" : " o_oc_route";
    }

    timestamp(value) {
        return value ? formatDateTime(deserializeDateTime(value)) : "";
    }

    panel() {
        return this.viewport()?.closest(".o_oc_workspace")?.querySelector(".o_oc_sim_panel");
    }

    go(index, playing = false) {
        if (!playing) {
            this.pause();
        }
        const item = this.state.result?.steps[index];
        if (!item) {
            return;
        }
        this.state.cursor = index;
        cancelAnimationFrame(this.frame);
        this.frame = requestAnimationFrame(() => {
            const viewport = this.viewport();
            const node = viewport?.querySelector('[data-id="' + item.step_id + '"]');
            if (node) {
                const bounds = viewport.getBoundingClientRect();
                const box = node.getBoundingClientRect();
                viewport.scrollBy({
                    left: box.left + box.width / 2 - bounds.left - bounds.width / 2,
                    top: box.top + box.height / 2 - bounds.top - bounds.height / 2,
                });
            }
            const list = this.panel()?.querySelector(".o_oc_sim_list");
            const row = list?.querySelector('[aria-current="step"]');
            if (row) {
                list.scrollTop += row.getBoundingClientRect().top - list.getBoundingClientRect().top - 8;
            }
        });
    }

    pause() {
        this.state.playing = false;
        clearInterval(this.playTimer);
        cancelAnimationFrame(this.frame);
    }

    play() {
        const s = this.state;
        if (s.playing) {
            this.pause();
            return;
        }
        const last = s.result.steps.length - 1;
        s.playing = true;
        if (s.cursor >= last) {
            this.go(0, true);
        }
        this.playTimer = setInterval(() => {
            this.go(s.cursor + 1, true);
            if (s.cursor >= last) {
                clearInterval(this.playTimer);
                s.playing = false;
            }
        }, 1800);
    }
}

import { Component, onWillStart, proxy, signal, useProps } from "@odoo/owl";
import { user } from "@web/core/user";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ControlPanel } from "@web/search/control_panel/control_panel";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

const ICONS = {
    "people": "M12 8a4 4 0 1 1-8 0a4 4 0 1 1 8 0 M2 20V19Q2 15 8 15Q14 15 14 19V20 M16 4Q22 8 16 12 M17 15Q22 16 22 20",
    "signup-forms": "M4 3H20V21H4Z M8 8H16 M8 12H16 M8 16H11",
    "campaigns": "M3 8H7L21 3V19L7 14H3Z M7 8V14L8 21H12L11 16",
    "workflow": "M9 5a3 3 0 1 1-6 0a3 3 0 1 1 6 0 M6 8V16 M9 19a3 3 0 1 1-6 0a3 3 0 1 1 6 0 M21 5a3 3 0 1 1-6 0a3 3 0 1 1 6 0 M18 8Q18 14 6 14",
    "query-objects": "M3 6C3 1 21 1 21 6S3 11 3 6V18C3 23 21 23 21 18V6 M3 12C3 17 21 17 21 12",
    "email": "M2 5H22V19H2Z M2 6L12 13L22 6",
    "experiments": "M8 3H16 M10 3V10L3 21H21L14 10V3 M7 15H17",
    "broadcasts": "M2 10L22 2L15 22L10 14Z M10 14L22 2",
    "api": "M7 3V8 M17 3V8 M4 8H20V11Q20 17 12 17Q4 17 4 11Z M12 17V22",
    "reports": "M3 3V21H22 M8 16V12 M13 16V4 M18 16V8",
    "email-service": "M3 4H21V10H3Z M3 14H21V20H3Z M7 7H8 M7 17H8",
};

function normalize(text) {
    return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/ł/g, "l");
}

// The Book source is text. Only emphasis and code spans have inline semantics here.
// Never pass document content to markup(), a URL attribute or an HTML parser.
function inline(text) {
    return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).filter(Boolean).map(part => {
        if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
            return { kind: "code", text: part.slice(1, -1) };
        }
        if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
            return { kind: "strong", text: part.slice(2, -2) };
        }
        return { kind: "text", text: part };
    });
}

function readCases(source) {
    const doc = { title: "", intro: [], groups: [] };
    const topics = new Map();
    let group, entry;
    const body = source.trim().replace(/^<!-- i18n .*?-->\s*/, "");
    for (const block of body.split(/\r?\n\s*\r?\n/)) {
        const text = block.trim();
        if (text.startsWith("# ")) {
            doc.title = text.slice(2);
        } else if (text.startsWith("|") && !group) {
            for (const line of text.split("\n")) {
                const row = line.match(/^\|\s*([^|]+?)\s*\|\s*\[([^\]]+)\]\(#([\w-]+)\)/);
                if (row) {
                    topics.set(row[2], { description: row[1], icon: ICONS[row[3]] || ICONS["signup-forms"] });
                }
            }
        } else if (text.startsWith("## ")) {
            const title = text.slice(3);
            group = { title, icon: ICONS["signup-forms"], ...topics.get(title), entries: [] };
            doc.groups.push(group);
            entry = null;
        } else if (group && /^### \d+\. /.test(text)) {
            const [, number, title] = text.match(/^### (\d+)\. (.+)$/);
            entry = { number, title, paragraphs: [], index: normalize(number + " " + group.title + " " + title) };
            group.entries.push(entry);
        } else if (entry) {
            entry.index += " " + normalize(text);
            if (text.startsWith("```")) {
                entry.paragraphs.push({ code: text.replace(/^```[^\n]*\n|\n```$/g, "") });
            } else {
                entry.paragraphs.push({ parts: inline(text) });
            }
        } else if (text && !text.startsWith("<!--")) {
            doc.intro.push(inline(text));
        }
    }
    return doc;
}

class UseCases extends Component {
    static template = "oducustomer.UseCases";
    static components = { ControlPanel };
    props = useProps(standardActionServiceProps);
    content = signal.ref();

    setup() {
        this.orm = useService("orm");
        const lang = (user.context.lang || "en").split("_")[0];
        this.state = proxy({ query: "", topic: "", open: {}, loading: false,
            language: ["ru", "pl"].includes(lang) ? lang : "en" });
        onWillStart(() => this.loadLanguage(this.state.language));
    }

    async loadLanguage(language) {
        this.state.loading = true;
        try {
            const text = await this.orm.call("oducustomer.campaign", "workflow_use_cases", [language]);
            this.doc = readCases(text);
            this.state.language = language;
            if (this.content()) {
                // Topic names and case numbers are stable across the three editions.
                this.content().scrollTop = 0;
            }
        } finally {
            this.state.loading = false;
        }
    }

    get results() {
        const { query, topic, open } = this.state;
        const words = normalize(query.trim()).split(/\s+/);
        const groups = this.doc.groups.map(group => ({
            ...group,
            entries: group.entries.filter(item => words.every(word => word.startsWith("#")
                ? word.slice(1) === item.number : item.index.includes(word))),
        }));
        const visible = groups.filter(group => group.entries.length && (!topic || topic === group.title));
        const entries = visible.flatMap(group => group.entries);
        return {
            groups, visible, entries,
            total: groups.reduce((sum, group) => sum + group.entries.length, 0),
            allOpen: entries.every(item => open[item.number]),
        };
    }

    filter(query, topic = "") {
        Object.assign(this.state, { query, topic });
        const { entries } = this.results;
        this.expand(entries, Boolean(topic || (query.trim() && entries.length <= 5)));
        this.content().scrollTop = 0;
    }

    expand(entries, expanded) {
        this.state.open = expanded ? Object.fromEntries(entries.map(item => [item.number, true])) : {};
    }
}

registry.category("actions").add("oducustomer.use_cases", UseCases);

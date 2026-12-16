import { describe, expect, test } from "@odoo/hoot";
import { click, edit, queryAll, queryFirst, select } from "@odoo/hoot-dom";
import { animationFrame } from "@odoo/hoot-mock";
import {
    defineModels,
    getService,
    models,
    mountWithCleanup,
    onRpc,
    serverState,
} from "@web/../tests/web_test_helpers";
import { mailModels } from "@mail/../tests/mail_test_helpers";
import { WebClient } from "@web/webclient/webclient";

class OducustomerCampaign extends models.Model {
    _name = "oducustomer.campaign";
}

defineModels({ ...mailModels, OducustomerCampaign });

const peopleEntries = [
    "### 1. Update customer records\n\nIn **People → Import CSV**, upload a contact file with `external_id`.\n\n" +
        "```csv\nexternal_id,name\nC-42,Łukasz\n```",
    "### 2. Find why a contact stopped receiving emails\n\nCheck **Activity** for the contact.",
    "### 3. Merge duplicate contacts\n\nCompare the contact emails.",
    "### 4. Export a contact list\n\nUse **Export CSV** for the contact segment.",
    "### 5. Tag VIP contacts\n\nSet the contact attribute `vip`.",
    "### 6. Archive inactive contacts\n\nFilter the contact list by activity.",
].join("\n\n");

// Mirrors the structure of doc/use_cases.md: i18n marker, title, intro, topic table, groups, numbered cases.
const ENGLISH = `<!-- i18n source-sha: 0123abcd -->
# Customer use cases

Choose a task. Use \`#12\` to jump to a case.

| Task | Where to look |
| --- | --- |
| Import contacts and inspect a profile | [People](#people) |
| Check a route | [Workflow](#workflow) |
| Notes without a known icon | [Misc](#misc-topic) |

<!-- reviewers: keep numbers stable -->

## People

${peopleEntries}

## Workflow

### 12. Check a route without sending email

Run the **Simulate** button.

## Misc

### 13. Café opening hours

Plain paragraph.

## Empty
`;

const POLISH = `# Przypadki użycia

## Ludzie

### 1. Aktualizacja klientów

Zaimportuj plik.
`;

const PEOPLE_ICON = "M12 8a4 4 0 1 1-8 0a4 4 0 1 1 8 0 M2 20V19Q2 15 8 15Q14 15 14 19V20 M16 4Q22 8 16 12 M17 15Q22 16 22 20";
const FALLBACK_ICON = "M4 3H20V21H4Z M8 8H16 M8 12H16 M8 16H11";

const topicButtons = ".o_oc_cases_topics button";
const caseButtons = ".o_oc_cases_item";
const searchInput = ".o_oc_cases_search input";

async function openUseCases(guides = { en: ENGLISH, pl: POLISH }, language = "en") {
    onRpc("oducustomer.campaign", "workflow_use_cases", ({ args }) => {
        expect.step(["workflow_use_cases", args]);
        return guides[args[0]];
    });
    await mountWithCleanup(WebClient);
    await getService("action").doAction({ type: "ir.actions.client", tag: "oducustomer.use_cases" });
    await animationFrame();
    // The guide is requested once, in the edition matching the user language.
    expect.verifySteps([["workflow_use_cases", [language]]]);
}

// textContent keeps the assertions independent of the desktop/mobile layout (innerText follows CSS).
function texts(selector) {
    return queryAll(selector).map((el) => el.textContent.replace(/\s+/g, " ").trim());
}

function visibleCaseTitles() {
    return texts(caseButtons);
}

async function search(text) {
    await click(searchInput);
    await edit(text, { confirm: false });
    await animationFrame();
}

describe("loading", () => {
    test("renders the guide title, intro, topics and collapsed cases in the user language", async () => {
        await openUseCases();

        expect(".o_oc_cases_toolbar h1").toHaveText("Customer use cases");
        expect(".o_oc_cases_toolbar select").toHaveValue("en");
        // Only the prose paragraph is intro: the i18n marker, the table and HTML comments are not shown.
        expect(".o_oc_cases_intro p").toHaveCount(1);
        expect(".o_oc_cases_intro p").toHaveText("Choose a task. Use #12 to jump to a case.");
        expect(".o_oc_cases_intro p code").toHaveText("#12");

        expect(texts(topicButtons)).toEqual([
            "All topics8", "People6", "Workflow1", "Misc1", "Empty0",
        ]);
        expect(`${topicButtons}:eq(0)`).toHaveAttribute("aria-pressed", "true");
        expect(`${topicButtons}:eq(1)`).toHaveAttribute("title", "Import contacts and inspect a profile");
        expect(`${topicButtons}:eq(1) path`).toHaveAttribute("d", PEOPLE_ICON);
        // An unknown anchor and a topic missing from the table fall back to the generic icon.
        expect(`${topicButtons}:eq(3) path`).toHaveAttribute("d", FALLBACK_ICON);
        expect(`${topicButtons}:eq(4) path`).toHaveAttribute("d", FALLBACK_ICON);
        expect(`${topicButtons}:eq(4)`).not.toHaveAttribute("title");
        expect(`${topicButtons}:eq(4)`).not.toBeEnabled();
        expect(`${topicButtons}:eq(1)`).toBeEnabled();
        expect(texts(".o_oc_cases_topics select option")).toEqual([
            "All topics", "People (6)", "Workflow (1)", "Misc (1)", "Empty (0)",
        ]);
        expect(".o_oc_cases_topics select option:eq(4)").not.toBeEnabled();

        expect(texts(".o_oc_cases_reading h2")).toEqual(["People", "Workflow", "Misc"]);
        expect(".o_oc_cases_reading section:eq(0) p.text-muted").toHaveText("Import contacts and inspect a profile");
        expect(texts(".o_oc_cases_options span")).toEqual(["Use cases 8"]);
        expect(".o_oc_cases_options button").toHaveText("Expand all");
        expect(visibleCaseTitles()).toEqual([
            "1Update customer records",
            "2Find why a contact stopped receiving emails",
            "3Merge duplicate contacts",
            "4Export a contact list",
            "5Tag VIP contacts",
            "6Archive inactive contacts",
            "12Check a route without sending email",
            "13Café opening hours",
        ]);
        expect(`${caseButtons}[aria-expanded=false]`).toHaveCount(8);
        expect(".o_oc_cases_example[hidden]").toHaveCount(8);
        expect(".o_oc_cases_example p, .o_oc_cases_example pre").toHaveCount(0);
        expect(".o_oc_cases_reading > .text-center").toHaveCount(0);
    });

    for (const [lang, expected] of [["pl_PL", "pl"], ["ru_RU", "ru"], ["de_DE", "en"], ["", "en"]]) {
        test(`opens the ${expected} edition for a ${lang || "language-less"} user`, async () => {
            serverState.lang = lang;
            await openUseCases({ en: ENGLISH, pl: POLISH, ru: ENGLISH }, expected);
            expect(".o_oc_cases_toolbar select").toHaveValue(expected);
        });
    }

    test("an empty guide shows the empty state without intro or toggle", async () => {
        await openUseCases({ en: "" });
        expect(".o_oc_cases_toolbar h1").toHaveText("");
        expect(texts(topicButtons)).toEqual(["All topics0"]);
        expect(texts(".o_oc_cases_options span")).toEqual(["Use cases 0"]);
        expect(".o_oc_cases_options button").toHaveCount(0);
        expect(".o_oc_cases_intro p").toHaveCount(0);
        expect(".o_oc_cases_reading > .text-center").toHaveText("No use cases match this search.");
        // Without a query there is nothing to clear.
        expect(".o_oc_cases_reading > .text-center button").toHaveCount(0);
    });

    test("switching the language reloads the guide and disables the selector meanwhile", async () => {
        const polish = Promise.withResolvers();
        onRpc("oducustomer.campaign", "workflow_use_cases", ({ args }) => {
            expect.step(args[0]);
            return args[0] === "pl" ? polish.promise : ENGLISH;
        });
        await mountWithCleanup(WebClient);
        await getService("action").doAction({ type: "ir.actions.client", tag: "oducustomer.use_cases" });
        await animationFrame();
        expect.verifySteps(["en"]);
        const content = queryFirst(".o_oc_cases_content");
        content.style.overflow = "auto";
        content.style.height = "50px";
        content.scrollTop = 40;
        expect(content.scrollTop).toBeGreaterThan(0);

        await select("pl", { target: ".o_oc_cases_toolbar select" });
        await animationFrame();
        expect.verifySteps(["pl"]);
        expect(".o_oc_cases_toolbar select").not.toBeEnabled();
        expect(".o_oc_cases_toolbar h1").toHaveText("Customer use cases");

        polish.resolve(POLISH);
        await animationFrame();
        expect(".o_oc_cases_toolbar select").toBeEnabled();
        expect(".o_oc_cases_toolbar select").toHaveValue("pl");
        expect(".o_oc_cases_toolbar h1").toHaveText("Przypadki użycia");
        expect(visibleCaseTitles()).toEqual(["1Aktualizacja klientów"]);
        expect(content.scrollTop).toBe(0);
    });
});

describe("reading", () => {
    test("opens a case and renders bold text, code spans and code blocks as text", async () => {
        await openUseCases();
        await click(`${caseButtons}:eq(0)`);
        await animationFrame();
        expect(`${caseButtons}:eq(0)`).toHaveAttribute("aria-expanded", "true");
        expect(`${caseButtons}:eq(0)`).toHaveAttribute("aria-controls", "oc-case-1");
        expect("#oc-case-1").not.toHaveAttribute("hidden");
        expect("#oc-case-1 p").toHaveText("In People → Import CSV, upload a contact file with external_id.");
        expect("#oc-case-1 p strong").toHaveText("People → Import CSV");
        expect("#oc-case-1 p code").toHaveText("external_id");
        expect("#oc-case-1 pre code").toHaveText("external_id,name\nC-42,Łukasz", { raw: true });
        expect(".o_oc_cases_example:not([hidden])").toHaveCount(1);
        expect(".o_oc_cases_options button").toHaveText("Expand all");

        await click(`${caseButtons}:eq(0)`);
        await animationFrame();
        expect(`${caseButtons}:eq(0)`).toHaveAttribute("aria-expanded", "false");
        expect("#oc-case-1").toHaveAttribute("hidden");
        expect("#oc-case-1 p").toHaveCount(0);
    });

    test("expand all and collapse all toggle every visible case", async () => {
        await openUseCases();
        await click(".o_oc_cases_options button");
        await animationFrame();
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(8);
        expect(".o_oc_cases_options button").toHaveText("Collapse all");
        expect("#oc-case-13 p").toHaveText("Plain paragraph.");

        await click(".o_oc_cases_options button");
        await animationFrame();
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(0);
        expect(".o_oc_cases_options button").toHaveText("Expand all");
    });
});

describe("search", () => {
    test("matches accent and ł-insensitive text and expands a short result list", async () => {
        await openUseCases();
        await search("LUKASZ");
        expect(visibleCaseTitles()).toEqual(["1Update customer records"]);
        expect(texts(".o_oc_cases_options span")).toEqual(["Use cases 1"]);
        expect(".o_oc_cases_options button").toHaveText("Collapse all");
        expect(`${caseButtons}:eq(0)`).toHaveAttribute("aria-expanded", "true");
        // The intro is only shown for the unfiltered guide; topic counts follow the search.
        expect(".o_oc_cases_intro").toHaveCount(0);
        expect(texts(topicButtons)).toEqual([
            "All topics1", "People1", "Workflow0", "Misc0", "Empty0",
        ]);
        expect(`${topicButtons}:eq(2)`).not.toBeEnabled();

        await search("cafe hours");
        expect(visibleCaseTitles()).toEqual(["13Café opening hours"]);
        expect(texts(".o_oc_cases_reading h2")).toEqual(["Misc"]);
    });

    test("a #number finds exactly that case", async () => {
        await openUseCases();
        await search("#1");
        expect(visibleCaseTitles()).toEqual(["1Update customer records"]);
        await search("#12");
        expect(visibleCaseTitles()).toEqual(["12Check a route without sending email"]);
        await search("#12 simulate");
        expect(visibleCaseTitles()).toEqual(["12Check a route without sending email"]);
        await search("#12 csv");
        expect(visibleCaseTitles()).toEqual([]);
    });

    test("more than five matches stay collapsed", async () => {
        await openUseCases();
        await search("contact");
        expect(visibleCaseTitles()).toHaveLength(6);
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(0);
        expect(".o_oc_cases_options button").toHaveText("Expand all");
    });

    test("no match offers to clear the search", async () => {
        await openUseCases();
        await search("invoice");
        expect(visibleCaseTitles()).toEqual([]);
        expect(texts(".o_oc_cases_options span")).toEqual(["Use cases 0"]);
        expect(".o_oc_cases_options button").toHaveCount(0);
        expect(".o_oc_cases_reading > .text-center p").toHaveText("No use cases match this search.");

        await click(".o_oc_cases_reading > .text-center button");
        await animationFrame();
        expect(searchInput).toHaveValue("");
        expect(visibleCaseTitles()).toHaveLength(8);
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(0);
        expect(".o_oc_cases_intro p").toHaveCount(1);
    });
});

describe("topics", () => {
    test("a topic button shows only that topic, expanded, until All topics is chosen", async () => {
        await openUseCases();
        await click(`${topicButtons}:eq(2)`);
        await animationFrame();
        expect(`${topicButtons}:eq(2)`).toHaveAttribute("aria-pressed", "true");
        expect(`${topicButtons}:eq(0)`).toHaveAttribute("aria-pressed", "false");
        expect(".o_oc_cases_topics select").toHaveValue("Workflow");
        expect(texts(".o_oc_cases_reading h2")).toEqual(["Workflow"]);
        expect(visibleCaseTitles()).toEqual(["12Check a route without sending email"]);
        expect(`${caseButtons}:eq(0)`).toHaveAttribute("aria-expanded", "true");
        expect(".o_oc_cases_intro").toHaveCount(0);

        // Even a large topic is expanded when picked explicitly.
        await click(`${topicButtons}:eq(1)`);
        await animationFrame();
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(6);

        await click(`${topicButtons}:eq(0)`);
        await animationFrame();
        expect(`${topicButtons}:eq(0)`).toHaveAttribute("aria-pressed", "true");
        expect(visibleCaseTitles()).toHaveLength(8);
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(0);
        expect(".o_oc_cases_intro p").toHaveCount(1);
    });

    test("the compact topic selector keeps the current search", async () => {
        await openUseCases();
        await search("contact");
        await select("People", { target: ".o_oc_cases_topics select" });
        await animationFrame();
        expect(searchInput).toHaveValue("contact");
        expect(`${topicButtons}:eq(1)`).toHaveAttribute("aria-pressed", "true");
        expect(queryAll(caseButtons)).toHaveLength(6);
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(6);

        await select("", { target: ".o_oc_cases_topics select" });
        await animationFrame();
        expect(`${caseButtons}[aria-expanded=true]`).toHaveCount(0);
        expect(texts(".o_oc_cases_reading h2")).toEqual(["People"]);
    });
});

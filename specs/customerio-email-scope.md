# Email feature map

The reference workspace review on 2026-12-06 included People, Segments, Data index, Automations, Broadcasts, Transactional, Message library, Design Studio, Reports, activity logs and workspace settings. It included an existing automation and its published workflow, the audience builder and a populated message editor. No source workspace data is imported.

| Reference workflow | OduCustomer implementation | Boundary |
| --- | --- | --- |
| Identify a person and review activity | Profile, external identifier, optional contact link, named events and consent history | One workspace per database. |
| Define an audience | Data Index, manual lists, nested dynamic rules for properties, events, link activity and other segments, consent-aware preview and explanations | Membership history records observations. Brief changes between scans can be missed. |
| One-time broadcast | Dedicated Broadcasts workspace with CSV matching, prior-send audiences, A/B tests, per-minute pacing, daily volume growth and SMTP feedback | Each issue takes an audience snapshot. Later opt-outs still apply. |
| Automation | Visual workflow designer, event or segment entry, waits, grouped conditions, Yes/No branches, ordered Multi-Split and percentage-based Random Cohort, Wait Until with a timeout destination, weekly calendar windows, shared continuations, exit event, optional exit on leaving the entry segment and participant paths | Once per contact by default. Optional re-entry modes cover distinct segment memberships, distinct attribute dates and matching event IDs. |
| Write and test content | HTML editor, reusable template, name personalization, preview and synthetic test delivery | The core message uses HTML with a component palette and desktop/mobile previews. |
| Inspect results | Participant deadlines, message states, SMTP acceptance counts and Mailpit captures | Unique opened and clicked emails plus timestamped per-link requests are observable on this stack. |
| Contact frequency | Rolling daily and weekly caps, minimum gap, priority and bounded deferral | Global marketing limits default to off. Transactional mail is excluded. |
| Subscription center | Translated signup, double opt-in, topic preferences, language audit, one-click opt-out | Interactive changes use CSRF protection. Mail clients can POST a separate delivery-bound grant. |
| Transactional and API-triggered sends | Transactional emails use a published template key, one profile, request data and priority delivery. Ordinary API campaigns support individual or audience scope. | Both paths require idempotent request keys and use the same consent and Mailpit transport as scheduled sends. |
| A/B email steps | Published A/B content, stable profile split and per-variant results | Operator selects the template for the next campaign. |
| Campaign performance | Inclusive send-date range, unique engagement, weighted rates, drilldowns and CSV export | Engagement is attributed to the original send period. |
| Saved reports | Private named periods, reopen with live metrics and delete with confirmation | Fixed inclusive dates per marketer. |
| Design Studio components | Shared conditional components, brand styles, language variants, per-language reporting and publication snapshots | Components appear before or after the main body. Fallback uses the default language. |

## Additional email capabilities in 20.0.1.64.0

| Area | Available | Boundary |
| --- | --- | --- |
| People | CSV mapping, reviewed creation or updates, permissioned export, asynchronous identify API | New profiles start unsubscribed. Identity conflicts require resolution. |
| Automation | Pause, resume, scheduled or immediate closure, finish or exit, archive, revision draft and status log | Each revision is independent. A send authorized before a stop can finish. |
| Records | Odoo model changes, links, unlinking and relative dates, preview, scoped attributes, exact-order queries and live exits | Installed supported models and named publisher rights govern access. ORM writes only. |
| Email | Snippets, inbox text, From and Reply-To, multipart, all-language preflight, UTM and direct URLs | Review validates syntax locally. No remote asset fetching or arbitrary template evaluation. |
| Recurring newsletters | Time-zone calendar, preview, overlap protection, issue history | Each edition uses the existing broadcast engine. |
| Transactional files | Contact, order, invoice or credit note PDF | One permitted document per message, contact ownership and publisher checks. |
| Goals | Contact and revenue targets, breakdown and credited-event drilldown | One credit per event per campaign, no currency conversion. |

The supported workspace is email-only. External channels, historical imports, outgoing webhooks, AI agents and an MCP product interface are outside this release. The service remains the public edge and the only SMTP client. The reference inventory is historical. The current [user guide](../addons/oducustomer/doc/user_guide.md) and [technical contract](../addons/oducustomer/doc/tech_spec.md) take precedence for shipped features.

The [Broadcasts inventory and implementation plan](customerio-broadcasts.md) covers the dedicated one-time send screens, historical results and the API-triggered automation entry point reviewed on December 9.

## Workflow editor coverage

The table above summarizes delivered workflows. The [December 7 editor inventory](customerio-workflow-inventory.md) compares all 26 palette entries with OduCustomer, including missing email workflow capabilities, channel setup screens, and partial matches.

Email cards support manual approval, suppression, an additional subscription topic and rolling frequency limits across campaigns. The workflow retains its published successor when one of these per-email checks skips a send.

Path experiments compare complete treatment routes against a no-email holdout. Success is a named profile event within a configurable window after initial assignment. Campaign results count unique participants, conversions and pending observations, and compare the treatment rates with the holdout.

A marketer can confirm a winner, including the holdout. Odoo routes subsequent first-time participants to that path and tracks them separately from the original groups.

The workflow can also write per-enrollment attributes and use them in later conditions and named branches. Participants exposes the effective values and whether an assignment ran.

Send Event bridges workflows through a named profile event. The downstream campaign receives its properties as triggering event data. Conditional steps and existing audience and consent checks govern subsequent mail.

Automatic winner selection closes the statistical sample at a fixed time, waits for its last conversion window and selects a path only when its lead clears the required margin against every other path. The default is manual selection.

Wait Until can check several named paths in order with separate conditions and a shared timeout. The participant history records the chosen path.

Event-triggered campaigns can route a waiting participant by a timestamp in the enrollment event, with before and after offsets and a shared timeout.

Each Email card has independent open and click settings. Campaign tracking gates both. The preferences link remains available in all four combinations.

The email service handles engagement HTTP traffic on its public origin. A durable queue smooths writes into Odoo, with an administrator-configurable concurrency limit of one by default.

## Workflow rehearsal and examples in 20.0.1.65.0

The designer supports a read-only contact simulation with example email outcomes, virtual time and highlighted paths. The user can test a trigger or branch in a saved draft before publishing. **Use cases** contains 45 worked examples in English, Polish and Russian. See the [request coverage map](../docs/oducustomer-use-cases.md).

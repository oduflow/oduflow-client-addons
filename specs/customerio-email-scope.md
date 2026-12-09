# Email feature map

The reference workspace review on 2026-12-06 included People, Segments, Data index, Automations, Broadcasts, Transactional, Message library, Design Studio, Reports, activity logs and workspace settings. It included an existing automation and its published workflow, the audience builder and a populated message editor. No source workspace data is imported.

| Reference workflow | OduCustomer implementation | Boundary |
| --- | --- | --- |
| Identify a person and review activity | Profile, external identifier, optional contact link, named events and consent history | One workspace per database. |
| Define an audience | Manual membership, email suffix, event and additional domain conditions with audience preview | Only supported profile fields are available to runtime evaluation. |
| One-time broadcast | Schedule a current-audience campaign with one email | The initial enrollment is a snapshot. Later opt-outs still apply. |
| Automation | Visual workflow designer, event or segment entry, waits, grouped conditions, Yes/No branches, ordered Multi-Split and percentage-based Random Cohort, Wait Until with a timeout destination, weekly calendar windows, shared continuations, exit event, optional exit on leaving the entry segment and participant paths | Once per contact by default. Optional re-entry modes cover distinct segment memberships, distinct attribute dates and matching event IDs. |
| Write and test content | HTML editor, reusable template, name personalization, preview and synthetic test delivery | The initial editor uses Odoo's HTML field. |
| Inspect results | Participant deadlines, message states, SMTP acceptance counts and Mailpit captures | Unique opened and clicked emails plus timestamped per-link requests are observable on this stack. |
| Subscription center | Global consent, topic selection, tokenized public preferences and history | Change requests are POSTs protected by CSRF. |
| Transactional and API-triggered sends | Published API campaigns, individual or audience scope, idempotent request keys | Same consent and Mailpit transport as scheduled sends. |
| A/B email steps | Published A/B content, stable profile split and per-variant results | Operator selects the template for the next campaign. |
| Campaign performance | Inclusive send-date range, unique engagement, weighted rates, drilldowns and CSV export | Engagement is attributed to the original send period. |
| Saved reports | Private named periods, reopen with live metrics and delete with confirmation | Fixed inclusive dates per marketer. |
| Design Studio components | Shared HTML blocks, ordered placements, personalized preview and publication snapshots | Blocks appear before or after the editable message body. |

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

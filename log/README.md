# Deployment Journal

Concrete Oduflow service operations are recorded here in English. General service
descriptions are in the [module deployment overviews](../README.md#services); reusable Oduscale
instructions are in the [administrator guide](../addons/oduscale/doc/admin_guide.md).

Use `YYYY-MM-DD-<environment>-<service-or-stack>.md` with the UTC operation date.
Append timestamped operations for the same scope and day; create a new entry for
another day. Preserve prior observations and label retrospective imports clearly.
Copy the [template](TEMPLATE.md), follow the [agent rules](../AGENTS.md#oduflow-deployment-journal)
and add an index row. Record unknown or inapplicable details explicitly.

| Date (UTC) | Environment | Scope | Result / provenance |
| --- | --- | --- | --- |
| 2026-12-08 | oducustomer-20 | [Email date trigger](2026-12-08-oducustomer-20-email.md) | Verified calendar-based admission and optional re-entry per distinct renewal date through Mailpit. Deployed event-frequency controls, cycle protection and per-order message fields. Verified manual and dynamic segment re-entry, participant entry history and consent across a service restart. Verified exit on segment departure, the path dialog and two Mailpit reminders. Verified per-step exit counts, distinct-contact drill-down and one Mailpit reminder. Verified the reason breakdown for overlapping exits, consent withdrawal and a goal. Checked clickable reasons and the individual journey paths for repeat exits. Verified optional segment re-entry spacing against an unlimited campaign in Mailpit. Verified skipped returns, local eligibility times and campaign navigation in contact Activity. Verified contact-local Time Window, valid and fallback zones, and timed delivery to New York in Mailpit. Verified the contact preview in draft and published Time Window cards. Deployed service-rendered signup forms and verified attribute mapping and confirmed campaign entry for new and existing contacts. Tested the form designer, shared header/footer and Mailpit confirmation across a design change. Verified shared logo upload, cached public images and campaign attribution from two tagged links. |
| 2026-12-07 | oducustomer-20 | [Email workflow conditions and calendar windows](2026-12-07-oducustomer-20-email.md) | Verified conditional waits, worker restart, local-time release, named splits, sticky cohorts and per-email review, consent and frequency limits using Mailpit. Compared two email paths and a control group against a profile event and verified winner rollout for both a treatment and a holdout. Verified journey attribute writes, conditional workflow events and an event-triggered follow-up. Verified automatic decisions for a winning email, a winning holdout and a tie, including 58 Mailpit captures. Verified ordered Wait Until paths, simultaneous conditions and timeout across a worker restart using four synthetic recipients. Verified trigger-relative waits across time zones and a worker restart with seven Mailpit captures. Verified per-email open and click settings and the campaign switch against five delivered messages. Deployed durable service-side tracking, a legacy ingress rule and bounded batch export; verified offline recovery with 100000 isolated requests. Added an administrator queue monitor and verified its count against the worker spool, then added oldest-event age and rolling confirmed throughput. Deployed the public email service boundary, consent forms, durable integration receipts and paged enrollment. Verified elapsed Wait Until paths and manual segment updates across a service restart, and event-payload admission through the public service. Verified Create or Update Person, dynamic segment entry and consent-isolated creation with Mailpit. Deployed scoped campaign/contact diagnostics and matched records in both application logs. Verified renewable 30-minute traces and continued Mailpit delivery after expiry. Verified Batch Update on 28 targets and all six People tabs, including attribute changes, SMTP outcomes and journey paths. Verified old and new attribute values and legacy history in Chrome, then verified the editing account and workflow campaign/step attribution. Verified clickable workflow waiting counts, the transfer of a synthetic contact between steps and one Mailpit capture. Verified the historical branch counts and all six drill-downs in a data-only campaign. Verified single-condition and named Wait Until output lists, both timeouts and one Mailpit reminder. Verified Random Cohort and experiment branch lists, a holdout winner with rollout, and treatment-only Mailpit delivery. Verified observed branch percentages and drill-downs on four published diagrams. Deployed minute snapshots and verified Email statistics, contact lists and the bounded worker with Mailpit. Verified skipped, failed and unconfirmed Email drill-downs. |
| 2026-12-06 | oducustomer-20 | [Email development stack](2026-12-06-oducustomer-20-email.md) | Odoo 20, async email delivery, engagement, API sends, A/B tests, saved reports, design blocks and visual workflow branches verified with Mailpit. |
| 2026-09-19 | terrific-squid-qa | [Odoo 19 PR verification](2026-09-19-terrific-squid-qa-odoo.md) | Fresh installation and 76 module tests passed; environment retained for user testing. |
| 2026-09-18 | odulogin-test | [Odoo 19 test environment](2026-09-18-odulogin-test-odoo.md) | Fresh installation and 8 module tests passed; retrospective entry imported on 2026-09-19. |
| 2026-09-15 | hr-headscale | [Environment removal](2026-09-15-hr-headscale-environment.md) | Teardown succeeded and absence verified; separate VPN services retained. |
| 2026-09-15 | hr-headscale | [OduMCP installation](2026-09-15-hr-headscale-odumcp.md) | Installed and verified; 327 tests passed; predecessor absent before rename. |
| 2026-09-14 | hr-headscale | [Oduscale, Headscale and VPN gateway](2026-09-14-hr-headscale-oduscale.md) | Historical installation reported successful; imported from the deployment README on 2026-09-15. |

Journal entries describe observations at their recorded dates, not guaranteed
current state. Secret values must never be included.

- [2026-09-20 — client addon branch regression](2026-09-20-client-addons-regression-odoo.md)

- [2026-09-21 — unified MCP verification](2026-09-21-odumcp-merge-odoo.md)

- [2026-09-21 — unified MCP clean installation](2026-09-21-odumcp-merge-fresh-odoo.md)

- [2026-09-21 — MCP major-version ports](2026-09-21-mcp-ports-odoo.md)

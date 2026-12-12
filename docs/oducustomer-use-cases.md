# OduCustomer use cases and decision history

Open **OduCustomer → Use cases** and search by subject or number. Choose the reading language in the header, even if Odoo has only English enabled. The same examples are available as standalone pages in [English](../addons/oducustomer/doc/use_cases.md), [Русский](../addons/oducustomer/doc/i18n/ru/use_cases.md) and [Polski](../addons/oducustomer/doc/i18n/pl/use_cases.md).

For a first rehearsal, start at **#12**. A customer with 99 points receives a simulated welcome. Changing that single value to 100 unlocks rewards. A purchase after 30 minutes leads to thanks, while two hours of silence lead to a reminder. Compare the selected outputs and times, then leave the simulator. No delivery should appear.

![A synthetic customer follows the qualifying path, purchases after 30 minutes and reaches the thank-you email in the Russian interface.](images/oducustomer-simulation-ru.png)

[See the case library with topic filters and search](images/oducustomer-use-cases-ru.png)

## From the original requests to working scenarios

This map covers the project conversation from the first request on 6 December 2026 through the workflow simulator. Short approvals are grouped with the feature that followed. Repeated proposals and operational troubleshooting are folded into the resulting behavior. Historical measurements belong in the [benchmark notes](benchmarks/) and deployment results in the [journal](../log/README.md).

| Question the user needs to answer | Cases | What to check |
| --- | --- | --- |
| Who is this person and why did an attribute change? | [1–3](../addons/oducustomer/doc/use_cases.md#people), 17–18 | Profile identity, consent, old and new values, actor, workflow step, segment explanation, activity and journeys |
| Can a public form start a campaign and retain its traffic source? | [4–8](../addons/oducustomer/doc/use_cases.md#signup-forms) | Form colors, shared branding, translations, verification, hidden URL fields, topic choices and the sent → confirmed → entered funnel |
| When should a person enter again or leave? | [9–11](../addons/oducustomer/doc/use_cases.md#campaigns), 19, 22 | Dates, new purchases, segment re-entry, minimum interval, stopping, replacing a published version and copying steps |
| Which path would this customer take, and when? | [12–18](../addons/oducustomer/doc/use_cases.md#workflow) | Simulated values, event filters, link destinations, ordered waits, event-relative time, time zones, event and data actions |
| Can I confirm exactly one order out of several for the same buyer? | [19–23](../addons/oducustomer/doc/use_cases.md#query-objects) | Order number or record identity, missing records, numeric conditions, currency and item rows, catalog fallbacks |
| How can I change content without surprising recipients? | [24–27](../addons/oducustomer/doc/use_cases.md#email) | Shared blocks, conditional copy, locale, tracking switches, direct links, manual approval and rolling contact limits |
| How can I compare paths and preserve the control group? | [28–30](../addons/oducustomer/doc/use_cases.md#experiments), 33 | Cohorts, two-template testing, attribution window, holdout, statistical evidence, winner and future entrants |
| How do I announce something once or on a schedule? | [31–35](../addons/oducustomer/doc/use_cases.md#broadcasts), 44 | Matched recipients, local send time, throughput, A/B sampling, link results, follow-up audiences and recurring newsletters |
| How does the store avoid repeat confirmations or sending the wrong document? | [36–37](../addons/oducustomer/doc/use_cases.md#api) | Request identity, a single synthetic recipient, order ownership and permission to render a document |
| Where did people leave and which message led to revenue? | [38–40](../addons/oducustomer/doc/use_cases.md#reports) | Waiting and exit lists, branch denominators, conversion attribution, currencies, send periods, private saved reports and CSV |
| Where is the delay and what can an operator safely change? | [41–45](../addons/oducustomer/doc/use_cases.md#email-service) | Tracking backlog, purchase queue, wait resolution, SMTP attempts and reasons, retries, daily volume, 4xx pauses and temporary trace |

## Decisions that changed the original design

- The initial Customer.io review defined an email workspace in Odoo 20. People includes Overview, Attributes, Segments, Sent, Activity and Journeys. The design keeps cases centered on contacts, campaigns, broadcasts and email.
- Public links, consent pages, forms and inbound API requests use the asynchronous service. The [service boundary](../specs/public-service-boundary.md) allows a private Odoo backend. Switching off an existing public administration URL is a separate infrastructure decision.
- Tracking bursts and scheduled delivery use bounded service concurrency. The contact simulator has no public interface and needs no service connection. Opening a diagram consults a summary while a simulation runs independently of live counters.
- A simulated message, a Mailpit test delivery, an accepted SMTP submission and a recorded conversion answer different questions. Only a separate, explicit delivery test exercises the transport. Use isolated synthetic recipients for that test.
- Historical migration and the skipped re-entry report were dropped. Additional channels, outgoing webhooks, four-way template tests, MCP and AI agent features are outside this release. A manual approval on a workflow step is distinct from a general draft queue.

For setup and diagnostics, see the [administrator guide](../addons/oducustomer/doc/admin_guide.md). For precise input boundaries, see the [technical specification](../addons/oducustomer/doc/tech_spec.md). The [user guide](../addons/oducustomer/doc/user_guide.md) covers individual controls.

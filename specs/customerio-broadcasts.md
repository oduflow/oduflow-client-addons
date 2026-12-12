# Broadcasts and one-time email sends

Research recorded on 2026-12-09 from the signed-in Customer.io workspace in Chrome. The findings below describe the new navigation. The OduCustomer plan is a proposal for a future release.

## What the marketer opens

**Broadcasts → Create broadcast → One-time send** starts a single audience message. “Announcement” appeared in the name of a sent newsletter. The creation form asks for a name, type and optional tags. Choosing **API-triggered** instead shows a migration notice and opens **Automations → Workflow** with an API-triggered draft. The API continues to call a one-time send a newsletter. [Broadcasts list](https://fly.customer.io/workspaces/199496/broadcasts) · [One-time send API](https://docs.customer.io/integrations/api/app/tag/newsletters/createnewsletter/)

The list has search by name or description, filters for channel, status, date, tag and topic, sorting, pagination and CSV export. Each row shows state, send/edit time and delivery, failure, open, click and conversion metrics. The sent row menu offered duplication, copying to a workspace and deletion. The separate Send volume screen has a date range, send type, individual broadcast or automation selector and chart refresh.

## Five screens in the email draft

| Screen | Inspected in the workspace |
| --- | --- |
| Content | Select Email. Create from blank, an existing message or template, or open the classic editors or agent entry point. Blank opens Design Studio with visual/code modes, envelope editing, review, test and mobile/dark previews. The content step has a combined open/click tracking switch, a test-group send control and an A/B test entry point advertising up to eight variants and a sample percentage. |
| Recipients | Choose conditions, everyone or CSV upload. The condition picker offered profile attribute, segment, message and previous one-time send. Delivery settings include subscription preference and a frequency limit. CSV identifies existing people using email, ID or phone. The upload screen explains that unmatched rows are skipped and extra columns ignored. |
| Schedule | Immediate or future send, date, time and time zone, with an option for the recipient’s time zone. Fixed rate has a volume, period and send mode. Daily ramp has starting volume, target volume and number of days. Recommend send time was disabled in this workspace. |
| Goal | Explicit goal or no goal. The event rule has optional property filters and a conversion window. Its starting action can be sending, opening or clicking a tracked link. |
| Review | Summarizes audience, goal, tracking, message, test group and schedule. An incomplete draft links directly to the settings that need attention, including missing recipients, subject/body and timing. |

The retained [email draft](https://fly.customer.io/workspaces/199496/broadcasts/newsletter/8/setup/content) and [API automation draft](https://fly.customer.io/workspaces/199496/journeys/automations/7/workflow) were created solely to inspect authoring. No test group, CSV import, trigger, schedule or send was executed.

## Reading an already sent announcement

| Screen | Inspected on the sent email |
| --- | --- |
| Overview | All-time counts and percentages, variation selector, CSV export, delivery and engagement details, spam, bounces, suppression and global/topic unsubscribes. The top-links table distinguishes unique and total clicks. The click heatmap overlays link counts on the email. There is also a send-volume chart. |
| Content | View the sent message in recipient context. A separate action can send a copy to an individual. |
| Sent | Per-recipient deliveries with date, action and status. Status and date filters, expandable rows, refresh and export. |
| Recipients | Read back the audience definition, tracking and send options of this send. |

The inspected [historical announcement](https://fly.customer.io/workspaces/199496/broadcasts/newsletter/7/overview/reports) was opened read-only. Reporting for an active send and the winner screen were outside the states present in this example.

## Runtime details from the official documentation

- A condition-based UI audience is estimated during setup and evaluated when sending starts. CSV uses existing contacts. Some workspace configurations also support skipping repeated email addresses among matched profiles. [One-time sends, recipients and scheduling](https://docs.customer.io/messaging/send/broadcasts/one-time-sends/)
- A marketer can pause a scheduled or sending broadcast. After a partial send, resuming continues with outstanding recipients. A sample test can deliver a winner to the remaining audience. Goals can also track segment entry or exit. These lifecycle operations were reviewed in the documentation. [One-time send lifecycle](https://docs.customer.io/messaging/send/broadcasts/one-time-sends/)
- API-triggered automation supports trigger data, audience overrides, scheduling by API, rate limits and expiry per invocation. Use the existing API campaign as the starting point for any future work here. [API-triggered broadcasts](https://docs.customer.io/messaging/send/broadcasts/api-triggered-broadcasts/)

## Proposed OduCustomer implementation order

1. **One-time email from the Broadcasts menu.** Give marketers a list and a form with Content, Recipients, Schedule, Goal and Review. Start with one template or editable email, contact preview, Mailpit test, a segment with topic and frequency settings, send now or at a fixed time, and an optional event conversion goal. Review should show the audience estimate, time zone and missing settings. One explicit confirmation publishes the send. Reuse the published email, tracking and delivery models under the hood.
2. **Execution and results.** Ship the first usable release with a due-time audience snapshot and basic results. Today campaign publication calls _freeze_audience immediately. For a future-dated broadcast, store its definition at confirmation and resolve the audience once when due. Page enrollment through the existing service and recheck consent before SMTP. Guard against duplicate enrollment on repeated worker claims. Show pending, SMTP accepted, skipped, failed, opened, clicked and converted, with a recipient drill-down. SMTP acceptance has its own label; a provider delivery event would be required to report confirmed delivery.
3. **Additional controls.** Add CSV selection by email or external ID, pause/resume, recipient-local schedules and pacing. Then add ranked links and a click heatmap using the existing tracking stream and minute summaries. Consider daily ramp and richer broadcast experiments separately. Email-only scope and the existing public service boundary apply throughout.

The first Mailpit acceptance case should schedule a message to a synthetic segment, change membership before the due time, then unsubscribe an eligible contact before dispatch. Compare captured recipients and MIME with the published content, exercise a repeated worker claim, and reconcile each outcome with the Sent list. Schedule, dispatch and reporting should share a single broadcast identifier.

## First release on Odoo 20

Version 20.0.1.45.0 implements the one-time email form, estimated audience and confirmation, due-time selection by segment and subscription topic, contact preview and Mailpit test, frequency limit, optional event goal, recipient outcomes and minute statistics. The email can be authored through the template picker. Scheduled times use the marketer’s Odoo time zone. CSV audiences, pausing, recipient-local schedules, pacing, click heatmaps and broadcast-specific experiments remain future work.

Version 20.0.1.46.0 adds pause and resume before and after audience selection. The captured audience and completed outcomes survive resumption.

Version 20.0.1.47.0 adds reviewed CSV selection by email or external ID in Recipients. The importer selects existing profiles, reports ambiguous and unknown keys, and saves the reviewed matches as a manual segment for the draft.

Version 20.0.1.48.0 adds recipient-local date and time with a configurable fallback zone. Audience membership and UTC deadlines are frozen at the first worker capture, starting at the UTC+14 boundary.

Version 20.0.1.49.0 adds a shared rolling limit on SMTP authorizations per broadcast. The Schedule tab sets the rate, Review shows the selected cap, and overflow waits for capacity.

Version 20.0.1.50.0 adds the 20 most-clicked destinations to broadcast Results, ranked by distinct recipients with total clicks alongside each URL. Counts are refreshed by the existing statistics worker.

Version 20.0.1.51.0 displays destination-level click counts in the published email preview, including zero-click URLs and links outside the top-20 table. Repeated placements share counts.

Version 20.0.1.52.0 exposes SMTP refusal codes and server text in the shared delivery log for broadcasts and workflow emails. The transport remains the isolated Mailpit service.

Version 20.0.1.53.0 adds recipient-domain SMTP pacing after three 4xx refusals within one minute. Broadcasts and workflow emails share the same domain allowance; slower broadcast caps still apply.

Version 20.0.1.54.0 retries a definitive temporary SMTP refusal for the same recipient after 1, 5 and 15 minutes. Each retry observes consent, pauses, broadcast limits and domain pacing. Permanent refusals, ambiguous outcomes and exhausted retries follow the existing terminal outcome rules.

Version 20.0.1.55.0 adds global SMTP retry counts to Email service for broadcasts and workflow emails. The minute snapshot reports emails awaiting reauthorization and retained terminal deliveries that exhausted the temporary-refusal retry policy.

Version 20.0.1.56.0 links both SMTP retry counters in Email service to the current matching delivery log entries across broadcasts and campaigns. The minute snapshot retains its own timestamp.

Version 20.0.1.57.0 adds a read-only Send attempts tab to the common delivery form. A successful retry keeps all preceding refusals in the same email history.

Version 20.0.1.58.0 adds a per-broadcast UTC daily ramp with equal planned increments and a configurable 4xx hold threshold. The Schedule tab shows the planned progression and the actual daily decision.

Version 20.0.1.59.0 keeps a dated history of applied limits, distinct emails attempted and refused, 4xx percentage, the growth decision and the following limit. It includes the last sending day when the broadcast completes.

Version 20.0.1.60.0 adds three controls from the inspected broadcast workflow.

- Recipients can follow up on a previous broadcast by SMTP acceptance, open, click or absence of clicks. A specific published URL can narrow either click condition. A segment or reviewed CSV can further restrict the result.
- Goal can require exact event properties and count from SMTP acceptance, the first open or the first tracked click.
- Schedule displays daily volume from the service summary, with an additional new-email count against the cap for ramped sends.

Version 20.0.1.61.0 adds two-template A/B tests to one-time sends. Marketers configure the sample percentage, click, open or conversion rate and observation minutes. A worker selects the winner, freezes the test results and releases the rest of the original audience.

Version 20.0.1.62.0 adds an optional two-sided significance check to the broadcast A/B decision. Marketers specify a fallback and may allow one extra period for the original sample. The test records the two possible cutoffs and explains whether evidence or the fallback determined the final variant.

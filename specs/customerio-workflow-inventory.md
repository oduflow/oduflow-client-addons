# Customer.io workflow editor inventory

Reviewed on December 7, 2026 (Europe/Chisinau). The source was the running Oduflow automation in Customer.io. Its canvas contained an entry trigger, two emails, two fixed waits, two randomized waits and a terminal exit. The fixed waits were one week and 999 days. Each randomized wait ranged from one minute to ten hours. The old campaign was inspected in place. A separate unpublished automation was used to open the other action editors. It uses a synthetic event name with no observed occurrences. No event was emitted and no test delivery, AI generation, provider connection or activation was requested. [Original workflow](https://fly.customer.io/workspaces/199496/journeys/automations/5/overview/workflow/actions) · [Inspection draft](https://fly.customer.io/workspaces/199496/journeys/automations/6/setup/workflow/actions)

The Add palette contained **26 entries in five groups**. Trigger and the terminal exit also appear on the canvas. Trigger is outside this count. At the time of inspection, OduCustomer exposed three editable card types, Email, Wait and Branch, plus a Finish destination. The comparison below refers to the implementation at 9640a04. [OduCustomer workflow model](../addons/oducustomer/workflow.py) · [Step and journey execution](../addons/oducustomer/models.py)

## Messages and AI

| Customer.io palette entry | Options observed in this workspace | OduCustomer coverage |
| --- | --- | --- |
| Email | Start from a template, an existing message, a blank message, a classic editor or an agent prompt. Content preview, settings, experiment and conditions. The old email offered up to four variants or a holdout test. Per-message settings cover open/click tracking, automatic send, queue draft or suppress send, subscription preference, frequency limit, waiting before the journey continues, and recommended send time. | Templates, shared blocks, contact/journey preview, per-step tracking, delivery policy, recommended send hours and two-variant A/B are available. Four variants and message-level holdouts are deferred. |
| Survey | In-app setup with a sample editor entry point for micro-surveys. | Outside email scope. |
| In-App Message | In-app setup for modals, banners and other app content. | Outside email scope. |
| Inbox Message | Enable a persistent in-app inbox with topics and engagement tracking. | Outside email scope. |
| Push Notification | Configuration entry points for iOS and Android push. | Outside email scope. |
| SMS | Connect an SMS provider. | Outside email scope. |
| Slack Message | Enable a Slack connection. | Outside email scope. |
| Generate with AI | Describe the desired action or start with a suggested use case. Generate the setup or configure it manually. The manual composer exposes model selection, prompt, knowledge sources and preview. Produces per-profile data or content for later steps. | No corresponding action. |

## Delays and flow control

| Customer.io palette entry | Options and behavior | OduCustomer coverage |
| --- | --- | --- |
| Time Delay | Duration, unit and optional action conditions. | Fixed waits are supported with equal minute bounds. Conditional execution uses a single event name. |
| Time Window | Day choices include any day, weekdays, weekends or selected days. Specific times expose start time, end time and time zone. | Missing. A fixed elapsed delay cannot express a weekday and local time. |
| Wait Until… | Add path offered Conditions, Delay, Trigger event time and Max time in the event-triggered draft. A delay path opens a step editor. Customer.io documents a maximum of 20 paths, with the leftmost matching path winning ties. [Wait Until reference](https://docs.customer.io/messaging/send/workflows/delays/wait-until/) | Missing. Existing branches evaluate once when reached. An intervening event does not release a timed wait early. |
| Randomized Delay | Separate minimum and maximum values and units, plus optional action conditions. | Supported in minutes with integer minimum and maximum. Rich action conditions are missing. |
| True/False Branch | Condition picker offered profile attribute, event attribute, event, segment, message and journey attribute. A message condition selects the channel and a specific message, then tests whether it ever or never met an outcome. Outcomes include sent, delivered, opened, clicked, suppressed, converted, bounced, failed delivery, spam or unsubscribe. | Partial. Yes/No destinations and reconvergence exist. Each card accepts one predicate: profile has a named event, or the last accepted email in this enrollment was opened or clicked. |
| Multi-Split Branch | Split by profile attribute, event attribute, journey attribute or segment. Two initial paths, Add, and an All others path on the canvas. | Missing. |
| Random Cohort Branch | Named paths with percentage allocations, add path, distribute evenly, and reuse the same path on re-entry. | Missing. The Odoo A/B split assigns an email template and does not route whole journeys. |
| Experiment | Select an experiment or create one. The initial branch displayed two paths with a 50/50 split. The product reference also describes holdouts, success metrics and manual or automatic winner selection. [Experiment reference](https://docs.customer.io/messaging/send/workflows/a-b-test-automations/) | Partial at email level only. No experiment that compares whole paths. |
| Exit | Palette action and terminal canvas destination. A branch-end exit terminates that path early. [Exit block reference](https://docs.customer.io/messaging/send/workflows/branches/exit-blocks/) | Finish can terminate either branch or an ordinary step. A separate campaign goal event can also end a journey. |

## Data

| Customer.io palette entry | Options observed | OduCustomer coverage |
| --- | --- | --- |
| Send and Receive Data | Webhook request composer with method, URL, headers, body, preview and a test control. The initial method was POST. Sending behavior, frequency limit, conversion tracking, waiting before continuing, experiment and conditions. | Missing as an outbound workflow action. The existing inbound send API serves a different purpose. |
| Create or Update Person | Target the current person or someone else. The composer can add, change or remove attributes; the card supports conditions. | Profiles can be edited in Odoo. There is no workflow card for creating or updating one. |
| Set Journey Attributes | Add or change attributes belonging to the current journey. The composer shows event data and profile attributes for preview; the card supports conditions. | Missing. The workflow path log does not provide user-defined variables. |
| Run LLM | Presets for content generation, profile qualification and recommendations; custom prompt mode. | Missing. |
| Send Event | Target the current person or another person. Pick an event name, add attributes and preview the event. The composer offers field-based and JSON modes. | Incoming profile events can trigger campaigns. A workflow cannot emit a configured event. |
| Batch Update | Select a set of existing profiles, then update their attributes or associate an event with them. | Missing as a workflow action. |
| Manual Segment Update | Add or remove a person, choose a manual segment, and apply conditions. | Manual segment membership can be changed in Odoo. There is no workflow action to change it. |
| Query Collection | Marked Premium. The workspace showed the prerequisite to add a first collection. The panel described selecting relevant records and storing results in a customer attribute. | Implemented with company catalogs, ordered item lookup, fixed/contact/event category and contact preview. Customer.io configuration beyond its prerequisite was not inspected. |
| Query Objects | Pick object type and relationship; filter, sort or randomize, limit the results, select object attributes and store results in a journey attribute. Table and stored-value previews are available. | Missing. |

## Entry, exit and editor controls

The new automation offered six trigger types: Attribute or Segment, Event, Geofence set, Form submission, Important date and Webhook. The Event trigger offered an event-data filter. The running automation had a segment trigger and a Frequency section. In OduCustomer the entry choices are current audience, profile event, enter segment and API request. Named-event ingestion and idempotent API enrollment already work.

The original editor exposed Measure, import from another workflow, zoom, email preview visibility, sticky notes and per-delay waiting counts. Selection in the draft exposed copy, copy to, move and delete. The original workflow displayed a Live warning. OduCustomer publishes an immutable revision and supports duplicating a campaign with its connections. It has a participant path view and campaign-level reporting.

## Email workflow priorities proposed after inspection

1. **Shared condition builder.** Add structured profile, event, journey, segment and per-message filters. Reuse the same predicates for branches, per-step conditions and conditional waits. This gives a marketer a way to ask whether a specific earlier invitation was clicked.
2. **Wait Until and Time Window.** Implement event-driven release, a persistent timeout with its own destination, and calendar windows with an explicit time zone. Verify early release, timeout, DST and worker restart using synthetic profiles.
3. **Multi-Split and Random Cohort.** Add named routes, an otherwise path, percentage allocation, sticky cohort selection and a visible route for each participant.
4. **Journey data and email controls.** Add journey attributes and event payloads, then per-email sending behavior, frequency limits and subscription overrides subject to the workspace consent policy.
5. **Path experiments.** Compare complete routes, define a success metric and support a holdout. The existing email-variant results remain useful for subject and content tests.

These are proposed additions to the email roadmap. The workspace setup screens are recorded to make the inventory complete. The implementation scope remains email.

## Implementation after the audit

The Odoo editor now has five card types. Email, fixed or randomized Wait, Branch, Wait Until and Time Window support the shared condition editor. A branch can use groups of rules. Wait Until offers one matching path and one timeout path. Time Window supports selected start days, overnight times and an explicit time zone. The email outcomes available as predicates are SMTP acceptance, opened and clicked. Event payload and API enrollment attributes are available to predicates. See the [runtime specification](email-runtime.md) and [December 7 verification](../log/2026-12-07-oducustomer-20-email.md).

At this stage Multi-Split and Random Cohort were next in the proposed order. Multiple competing Wait Until paths, trigger-relative time paths, in-workflow attribute writes and provider-specific email outcomes remain open.

## Named routes delivered on December 7

The editor now has seven card types. Multi-Split supports ordered attribute comparisons and segment membership with an All others path. Random Cohort supports named paths, whole-percentage shares, even distribution and optional reuse on re-entry. Both are visible in participant paths. The original comparison table describes the inspection baseline. The next email controls in the roadmap are per-message sending behavior, frequency limits and subscription handling within the workspace consent policy. Read-only journey attributes already exist for API enrollments. An action for writing attributes inside the workflow remains open.

## Per-email controls delivered

Email cards now offer automatic sending, draft review and suppression, an optional additional subscription topic and a rolling per-profile frequency limit. The delivery log exposes the review action and reason for each skip. The next planned workflow feature is path experiments with a success metric and a holdout. Subsequent releases added per-message tracking and opt-in send hours based on contact clicks.

## Path experiments delivered

The email designer includes an eighth card, Path experiment. A marketer defines a profile event, measurement window, named treatment paths and a no-email holdout. Each treatment can contain multiple steps. The campaign compares observed event conversion across paths. A marketer can select any path as the winner. First-time entrants then follow it automatically, while previous participants keep their paths. Automatic selection is also available with a fixed enrollment deadline, complete observation windows and a minimum sample per path. Results explain the decision and support an inconclusive outcome. The [December 7 verification](../log/2026-12-07-oducustomer-20-email.md) records the three-arm Mailpit run.

## Set Journey Attributes delivered

A ninth card writes fixed text or copies top-level profile, entry event and journey values into the current enrollment. Existing conditions, branches and Multi-Split read the effective values. The participant path displays them. Send Event remains an open workflow action.

## Send Event delivered

The tenth card records an event on the current participant or a selected existing profile. It supports attribute rows, fixed JSON properties, conditional execution and a sample-enrollment preview. Event intake can enroll a downstream campaign, release a conditional wait or satisfy an experiment goal. Published and editable examples are recorded in the [December 7 verification](../log/2026-12-07-oducustomer-20-email.md).

## Ordered Wait Until paths delivered

Wait Until now supports named paths with individual rule groups, priority ordering and a separate timeout. The workflow can finish or continue on each output. A matching path takes precedence over timeout for timestamped evidence within the deadline. Elapsed delays per path and waits relative to a trigger timestamp remain open.

## Trigger event time delivered

An ordered Wait Until path may release at a timestamp from the triggering event, or before or after it by a configured number of minutes. The editor displays the field, direction and offset. A cancellation path may take precedence. An independent elapsed delay per path remains open.

## Per-email engagement tracking delivered

The Email card now controls tracking of opens and clicks independently. The campaign switch applies across steps. The published configuration covers both A/B variants and a specific-message condition validates its source metric.

## Elapsed time and Manual Segment Update delivered

Ordered Wait Until paths now accept elapsed minutes measured from step entry. They compete with condition and trigger-time paths in the displayed order. Manual Segment Update adds or removes the current participant from one manual segment and supports shared step conditions.

## Entry event filters delivered

Event-triggered campaigns can match named event properties using grouped Equals, Contains and Exists rules with optional negation. Campaign copies carry editable rules. Existing scheduled campaigns with an empty filter retain name-only entry.

## Create or Update Person delivered

The designer supports current-participant and external-ID targets, optional creation with an email, conditional execution and custom attribute assignment or removal. Dynamic segments can use an exact text attribute match to start another campaign.

## Batch Update delivered

The email designer can apply attribute changes or record an event on existing members of a selected segment. Each enrollment runs its own batch. The private service claim processes resumable pages and records the totals on the participant path. Outbound webhooks and four-variant email experiments are deferred.

## People profile inspection in Chrome

On December 7, 2026, the six profile tabs were opened in the signed-in workspace. Overview showed subscription preferences, attributes, recent activity, recent deliveries, and data-driven and manual segments. Attributes showed identifiers and recent changes. Segments listed type, name/description and entry time. Sent offered a status selector and date range, with action, recipient, status and creation date. Activity offered date filtering, event type and name, timestamp and processing metadata. Journeys was the contact’s enrollment view.

OduCustomer now follows the six-tab structure using its own profile, segment, delivery, activity and enrollment records. Membership is evaluated from current Odoo data. Segment entry dates and separate processing timestamps are unavailable for sources that do not record them. The scoped profile form has no Relationships, Devices, Live Notifications or Drafts tab.

## Contact attribute date delivered

The Important date use case supports one enrollment per contact or one per distinct top-level YYYY-MM-DD profile value, with a campaign time zone and optional offset in calendar days.

Profile event campaigns now offer once per contact and for each matching event. The participant list shows the external ID for each enrollment.

Enter segment campaigns support an optional new journey on each return to a manual or dynamic segment. Participants shows the entry number and time.

Enter segment campaigns also support an optional exit when the contact leaves. The participant path shows the end time and early-exit reason.

Published cards expose distinct contacts who exited at that step via the minute summary. The drill-down lists one row per contact with exit count and latest exit time. View path shows the recorded step.

The exit drill-down shows the saved distinct contact count for each reason. Each live contact row lists the reasons recorded at that step.

Selecting a reason count opens individual journeys at that step for that reason, including repeat exits by the same person. Each result links to its own path.

On every segment entry supports an optional minimum interval in whole days per campaign and contact. A skipped return preserves the last qualifying entry time. Zero keeps the original behavior.

Time Window supports a fixed zone or the participant’s timezone profile attribute with a fallback zone chosen on the step.

Time Window includes a contact preview with an editable arrival time, the effective zone, fallback reason and expected passage.

Form submission entry is implemented as Confirmed signup form. Marketers configure the public page and text attribute mappings in Odoo. The email service renders it and an explicit confirmation POST enrolls the eligible contact.

Confirmed form entries preserve the signup form and its hidden URL attributes on each journey. Branch and Multi-Split can route on these original attributes. Contact Journeys and View path show the admission source.

The workflow designer can copy selected steps and their internal connections into another draft. Branch and Wait Until can test a specific email for a skipped, failed or unconfirmed delivery.

## Query Objects delivered

The palette includes Query Objects for profile events, the linked Odoo contact and optional Sales orders. Marketers select the fields, choose the source-specific filter, chronological order or bounded sample and save one value or a list to a journey attribute. Preview displays the rows and stored value for a selected contact. Queries follow the exact profile-to-partner or event relationship. Customer.io’s general object relationship system is outside this implementation.

Attribute-based Branch and Multi-Split rules now support numeric equality, strict and inclusive thresholds, and inclusive ranges. This supports routing by a Sales order total saved by Query Objects.

## Click destinations and Query Collection delivered

Specific-email rules can match an exact destination from the message and its variants. Branch and Wait Until share the picker and its published rule. Query Collection reads marketer-maintained company catalogs, saves a scalar or list on the contact and journey, and lets email templates display the selected names.

Query Collection now offers optional Items found and Collection empty destinations. Published diagrams show each output’s distinct contacts and share, with a click through to individual passage counts.

Email conversion is available on Email cards, with a named profile event and window. Branch and Wait Until can select Converted on a specific earlier email. The published count opens the converted contacts.

The designer now includes manual zoom, a reset to 100% and automatic fit to width for draft and published workflows.

## 20.0.1.64.0

The earlier inventory records the observed interface and implementation at discovery time. Record triggers now cover creation, changes, relationship transitions and relative dates on supported Odoo models. The designer shows the source and opens the trigger preview. Entry rules evaluate source values before admission. Only published properties become shared journey attributes. Query Objects can restrict the order lookup to the trigger record.

Campaigns can pause and resume, stop on a deadline, complete existing journeys, exit immediately, archive and copy to a new revision. Shared goal attribution covers all email steps and exposes the credited events. Links excluded from rewriting drop out of exact-click selection and click-based goal eligibility. Review validates the full published message graph at schedule time.

## 20.0.1.65.0

**Simulate** opens a private scenario inside Workflow designer. The user selects an existing contact, changes a few example attributes, models events or a specific email outcome and follows numbered cards and colored arrows. The timeline explains which rule passed and when the virtual clock advanced. The same scenario can be edited and compared with a timeout. Automatic sending, manual approvals, suppression and review have separate outcomes. No test delivery is created.

For a reproducible exercise, open **Use cases** and search for `#12`. The [case library](../addons/oducustomer/doc/use_cases.md) also covers the other workflow features above. The [coverage map](../docs/oducustomer-use-cases.md) connects earlier requests to the current behavior.

# Email administration

Install the addon on Odoo 20. Assign Customer Marketing to operators. Give the separate service account Customer Delivery Service and issue a scoped, expiring RPC key. Configure the public HTTPS service URL in Email service. Recipients use this origin for all links provided by the module. The worker reads its key from the mounted credential at startup. Rotate it by replacing the file, restarting the service and revoking the old key.

Configure the isolated outgoing mail server to use Mailpit on port 1025. Build and start the async worker as described in the [deployment overview](../deploy/README.md). Check its readiness and compare captured messages with the Odoo delivery log. Investigate uncertain deliveries before taking any manual action. Restrict mailbox access to the team network.

## Email send API

Assign Customer Email API Sender to a dedicated integration account. Use a scoped service bearer on the service hostname for the synchronous endpoint `/json/2/oducustomer.send.request/send`. Supply `campaign_id`, a unique `request_key` and optionally `profile_external_id`. Omit the profile to enroll the published campaign's eligible audience. Reuse the same key and payload on retry. The response contains the original enrollment count and request ID.

Keep the public email service reachable by recipients. Public tracking routes use opaque tokens and redirect only to destinations stored when preparing an email. Only static absolute HTTP and HTTPS links are rewritten. Preference links are independent of tracking.

## Data used by workflow rules

Pass an optional JSON object in `payload` to `oducustomer.event.track` for rules on the triggering event. Pass an optional JSON object in `attributes` to `oducustomer.send.request.send` for rules on an API enrollment. Reuse the same object with the same idempotency key on retry. Enter a top-level key in the rule. Equals and Contains compare scalar values as text. Exists checks for a non-null value.

Odoo stores the waiting deadline in UTC. After an interruption, timestamped clicks, opens and profile events can still satisfy a wait if recorded by its deadline. Current profile attributes and segment membership have no historical snapshot. A wait relying solely on them takes the timeout route if it resumes after the deadline.

## Recording an experiment goal

Send the marketer's configured event name for the correct profile through `oducustomer.event.track`. For example, a product integration can record `trial_activated` when activation succeeds. Send this event for all qualifying profiles, including those who received no campaign email. The report uses the recorded event time in UTC. Reuse the same event ID on retry. The measurement window starts when the profile reaches the experiment card.

Customer Marketing users with campaign write access can confirm a winner from Path experiments. Enable the optional Selected by and Selected at columns to audit the decision. A copied campaign starts with a fresh allocation and decision.

An API request can supply the initial journey attributes. Each enrollment can overwrite or extend its own values during the workflow. Retrying the original request uses the original payload for the idempotency check. The participant path shows the effective values for that enrollment.

An event-triggered campaign applies its published audience and enrollment rules to the target profile. Email delivery uses the ordinary consent checks. Each Send Event step records at most one event per enrollment, even when processing is retried. A separate API enrollment can record a new event. For troubleshooting, open the event on the target profile and use Source enrollment and Workflow step to locate its origin.

The delivery service checks closed automatic experiments during its regular segment refresh, normally once per minute. A later refresh completes the evaluation after the assignment boundary and all sampled observation windows have closed. A service restart resumes outstanding decisions. The report keeps the sample counts and time used for the decision. When duplicating an automatic experiment, set a new closing time on the copy.

After restarting the delivery service, review the condition deadline and the selected path under Participants. Waiting enrollments resume using their original published path order and deadline.

For an unexpectedly timed message, compare the entry event’s timestamp field and offset with the published path and the participant’s condition deadline. Different explicit time zones can represent the same instant. Restarting the service preserves the deadline.

When diagnosing a missing open or click, check the campaign switch and the Tracking tab of the specific published email. A condition on a specific email requires that email to track the selected metric. For an A/B email, enable at least one metric. Both variants use the same settings.

Open OduCustomer → Email service as a system administrator. Set the public HTTPS tracking origin and configure the maximum concurrent Odoo requests, targets per batch and export interval. Defaults are 1 connection, 250 distinct targets and 5 seconds. The service reads changes within its regular ten-second settings poll when Odoo is available. Raising concurrency can occupy additional Odoo workers. A separate bus WebSocket receives control notifications.

Keep the tracking spool on a writable persistent volume. Preserve the token catalog and unacknowledged exports across upgrades. Back up the spool with SQLite’s backup API. The deployment overview describes the legacy-host ingress rule, credential mount and recovery procedure.

In Email service, Service queues shows waiting items, the age of the oldest waiting item at the time of the report, and confirmations in the preceding 60 seconds. Opens and clicks counts individual hits, including repeated hits and batches awaiting a reply. Incoming events counts distinct event receipts accepted through the public API. Purchases is the subset with the exact event name `purchase`. An event being retried or awaiting a reply stays in the waiting count. Once Odoo rejects an event, it leaves the queue without a confirmation. Replaying a receipt does not count it twice.

The open form refreshes every ten seconds and shows the service report time in your time zone. An empty queue shows “Queue empty” and can still have recent confirmations. Before the first report the form shows a waiting message. After one minute without a report it marks the last values as overdue. Measurements omitted by an older service show “Unavailable”.

For asynchronous integrations, submit an event to `/api/v1/events` or a send to `/api/v1/sends`. Follow the receipt URL in the response with the same credential. A queued receipt means durable acceptance. An applied receipt includes the outcome in Odoo. For a large broadcast the audience is fixed before background enrollment finishes. Administrators use the private Odoo address. See the [deployment overview](../deploy/README.md) for credentials and the VPN cutover.

## Read workflow traces

Filter the Odoo and worker logs for OC_TRACE. Each line contains a JSON object. Use profile_id to follow a contact across campaigns, campaign_id to follow a campaign and journey_id to isolate one enrollment. Use delivery_id to join the claim, authorization and SMTP result. Node positions start at one and next_step zero means Finish. The rule result records only predicates actually evaluated. For older revisions a rule ID or node label may be absent.

In Oduflow, use the environment log for Odoo and the oducustomer-service container log for the worker. On the development host, this command selects a single journey from the last hour. Replace 18504 with the enrollment ID.

```sh
docker logs --since 1h oduflow-1-svc-oducustomer-service 2>&1 | sed -n 's/^.*OC_TRACE //p' | jq -c 'select(.journey_id == 18504)'
```

Odoo logs observations immediately. The service mirrors committed observations on its normal claim poll. Match trace_id to identify a repeated or mirrored record. Native SMTP records have origin service. Capture time and batch processing time can differ for engagement events. A service interruption can delay the mirror. Pending rows become eligible for periodic cleanup after 24 hours. Application log retention is managed by the host. The worker checks the deadline before each local SMTP observation, including for a delivery already claimed. Manual changes apply to the next claim. Records captured before expiry can reach the service log later. Use observed_at to place them in time.

Logs include internal record IDs and configured workflow labels. Keep personal information out of those labels. Message bodies, recipient addresses, event payloads, comparison values, tracking URLs and credentials are excluded from trace fields. Tracing a large campaign increases log volume for every participant.

## Operate Batch Update and contact history

Batch Update uses the service’s normal private claim poll. While a journey is Processing batch, committed pages survive a worker restart. Inspect View path for the affected and selected totals after completion. For a live investigation enable a timed trace on the source campaign or a target contact.

Marketers can see previous values in a contact’s Attributes tab, even after a value is removed. Older history entries show the saved names and indicate that values were not recorded. Older enrollments can lack an entry timestamp, and older deliveries can lack an outcome timestamp. The contact workspace displays available records. Tracking activity shows the latest observation per tracking target. Open the delivery to see its hit counts.

Older history rows show the executing Odoo account when available. They can identify a service account, but the campaign and step were first captured with this update.

The email service refreshes statistics for recently viewed published campaigns, processing one campaign at a time through the configured Odoo connection pool. The default limit is one. An older timestamp can indicate pending work or a disconnected service. After the last view, regular refreshes stop once its three-minute demand window expires. The saved figures remain available when the diagram is reopened.

The branch report uses recorded workflow decisions and is available to Customer Marketing. The upgrade also matches earlier Multi-Split visits against their published path labels and destinations. If an old custom path called All others shared its destination with the fallback, visits that cannot be distinguished are omitted from the output counts.

The upgrade adds earlier Wait Until decisions to the branch report using the recorded outcome and the path names frozen at publication.

Upgrading restores historical Random Cohort and Path experiment output counts from recorded assignments, including holdout and rollout visits. The report uses the private Odoo database and requires Customer Marketing access.

When the worker’s send lease expires after authorization, the delivery records the missing confirmation as its reason. Older records can have an empty reason or outcome time.

Starting at Starts at, a date campaign admits each eligible contact once by default, or once per distinct attribute date when that frequency is selected. Consent, topic and segment membership are checked for each new date. Existing scheduled campaigns keep their original frequency. The service checks the local calendar day and periodically picks up date, segment or consent changes during that day. Store the date as YYYY-MM-DD. Timestamps, missing dates and invalid values do not qualify. If the service misses the entire matching day, the reminder expires.

Use a distinct event ID per business occurrence and reuse it when retrying the same payload. For example, put {{event.order_number}} in the email subject or visible message text. At send time it reads the top-level scalar order_number from that journey’s entry event. Absent or structured values render as empty text. The profile-only template preview has no entry event. A workflow emission is recorded, but a campaign already in its chain of source journeys cannot be started again by that emission.

For recurring segment campaigns, Odoo records membership changes from profile and segment edits. The service picks up pending entries in batches using its configured Odoo connection limit. An interruption between leaving and rejoining preserves both changes. A change to a dynamic segment definition can qualify members again. Check the segment before editing its rules on a running campaign.

A contact needs global consent and any required topic at entry, admission and email authorization. Renewing consent while still in the segment does not by itself start another journey unless consent is part of the segment rule. A workflow cannot restart a campaign already in its own chain of event and segment entries.

Exit on leaving segment applies to both frequencies of Enter segment campaigns. Pending departures survive a service interruption. Leaving cancels drafts and email awaiting send authorization. A message already authorized can still reach SMTP, and its receipt updates the delivery record. The closed journey sends no follow-up. Earlier journeys retain the outcome information available when they ended.

The existing minute summary calculates distinct exited contacts per published step. Opening the diagram reads the saved counts. The contact list reads current records and may show newer exits. Only exits with a recorded step contribute. Exits before the first step, between steps and historical exits without a recorded location have no step attribution.

The exit breakdown shares the workflow snapshot and its update time. The service counts distinct contacts for the whole step and for each recorded reason in the same aggregation. When opening a list from an older snapshot, return to the workflow after its next refresh to see the breakdown. The list reads current exit records. An exit with a known step and a missing reason appears under Reason not recorded.

Reason buttons open the current journey records under the marketer’s normal read permissions. The button count comes from the saved minute summary and counts contacts. A more recent exit can appear in the journey list before the next summary. Reason not recorded opens the exits with a missing reason for the selected step.

The service evaluates elapsed time in UTC from the membership entry that started the previous journey. The time of exit, worker processing and email delivery are independent of this setting. Missed intervals are never queued for a later send. Existing campaigns default to zero and published campaign settings are locked. Consent is checked for each admission. A return without consent or within the minimum interval leaves the previous qualifying entry time in effect.

The worker records the reason when it processes a return. Activity can therefore appear after the contact returned. Recording starts with this upgrade. Earlier returns and entries without consent have no interval-skip record.

Store an IANA zone name in the top-level timezone profile attribute. People → Attributes can edit it. Each Time Window has its own fallback. The worker evaluates local calendar time when the journey reaches the window and again at its next scheduled check. Changing the profile attribute alone does not move that check forward.

Marketers can preview a calendar window for a readable contact without enrolling that person. The calculation uses current profile data and the calendar on the selected step. The result assumes the participant reaches and executes that step at the chosen time.

Forms are rendered by the public email service. Publish only the service /forms prefix and configure the public HTTPS service URL in Email service. Publish changes can take up to about 30 seconds to reach the service. Form definition changes invalidate outstanding confirmations for the old definition. Links last 24 hours. If two contacts share one email address, resolve the duplicate before asking the visitor to retry. Development confirmations and campaign mail use example.test addresses and Mailpit.

In Email service → Public form layout, set the shared header and footer. Each is optional plain text and can contain line breaks. The preferences page uses both service defaults. Each signup form can override them independently. Appearance changes reach the public service on the usual catalog refresh and preserve pending confirmation links.

Upload a PNG or JPEG under Email service → Public form layout → Shared form logo and save. Odoo scales the image to fit 640 × 240 pixels. The public service displays it above any header text on signup, confirmation and preference pages, including forms with custom headers. Replace or clear the image here to update all forms on the next catalog refresh.

After upgrading, confirm a tagged test registration through Mailpit and check People → Journeys → View path for its original form and tagged link. Source capture starts with new form admissions. Changing the form title, the parameter mapping or a contact attribute later preserves the recorded entry.

Source statistics start with registrations accepted or confirmed after the upgrade. Previously completed registrations are outside this reporting period. The service sends pending submissions with its regular settings sync, normally every ten seconds. Reopen or refresh the form to see updated figures. A source may have more confirmations than admissions if no campaign was eligible or the contact had already entered.

Both conversion rates use the source counters already available in Odoo. Existing rows show the rates as soon as the upgraded report is opened.

A failed or unconfirmed handoff normally leaves its participant in Needs review. A published workflow can continue when a reachable Branch or Wait Until explicitly checks that outcome for the affected email. Check the delivery log for the original result. A late definitive receipt updates the delivery and can wake a pending wait. It does not resend the original email or reverse an already selected branch.

Query Objects runs database reads with the publishing employee’s current access in the company selected at publication. Publish and preview from a named internal account. Check which fields may be shared with marketers before publishing because selected values become part of the journey history. Records hidden by access rules are omitted. If the account is archived, loses the selected company or loses model or field access, the journey exits at the query step and View path records the reason. The optional Sales source requires the sale module and read access to orders. The worker needs no additional Odoo permissions or public endpoints.

Deploy the worker version supporting journey placeholders before enabling them in campaign templates. The service uses the existing private delivery claim and SMTP connection. Test with a complete synthetic enrollment so the email step can read the values written by preceding steps.

Deploy the matching worker image before publishing templates that use the money filter. Odoo Preview and the worker use Babel currency conventions. Supply a locale such as ru_RU or en_US in the contact’s locale attribute when importing contacts. A missing or unrecognized locale falls back to en_US.

The async service refreshes recommended send hours through its existing private workflow-summary call. A new installation or upgrade progressively picks up recorded clicks, including historical messages. Inspect a test contact in Email → Sending → Preview send time to see how many messages have entered the sample. When the worker or tracking export falls behind, scheduling uses the most recently processed sample and applies the fallback hour until three messages qualify.

Marketers maintain collections within their allowed companies. Publish the lookup in the company that owns the catalog. Execution reads current items with the publisher’s current permissions. Losing access exits the journey at the query. Archiving a collection yields an empty result for existing steps. Click conditions reuse the existing private tracking export and its delivery timestamps.

Send the goal event with the contact identifier and a stable event ID. A retry should reuse that ID. Attribution uses the recorded event time, including the original intake time for events buffered by the service. Goals apply to deliveries made with a published goal. Each campaign attributes its own eligible events independently.

For a Wait Until based on a profile event or email conversion, check the incoming profile event receipts if a decision is late. An older queued profile event for another contact can also hold the step. If any path tests an open or click, check the tracking queue as well. Compare the event time in contact activity with the decision time in the journey path.

In Email service, the connection limit applies to tracking exports and queued profile events. With a limit of two, the service can send two batches of up to 32 events each when they belong to different contacts. Requests for the same contact keep their queue order. For prefork Odoo, use ODOO_BUS_URL for the internal evented origin and ODOO_URL for HTTP RPC.

One-time broadcasts use the existing email service and its private admission and reporting calls. If a scheduled broadcast is overdue and Audience selected at is empty, check the service connection to Odoo. Once an audience is selected, compare its size with the recipient list and use the delivery log to investigate SMTP outcomes. Pending includes selected contacts waiting for admission or delivery.

An authorized SMTP batch may finish after a pause. A paused broadcast with an audience keeps its pending work across service restarts.

Upgrade Odoo before replacing the async service with the SMTP diagnostics image. To verify refusal reporting, enable Chaos on an isolated Mailpit instance and reject one sender and one recipient, then disable Chaos and confirm a successful capture. Check the code and server text in Delivery log. The existing outcome and retry rules still apply.

Open **Email service → View slowed domains** to see domains currently limited by temporary SMTP refusals. Each row gives the last 4xx code and time, the next allowed send and the end of the slowdown. Matching uses the domain after @ in the envelope address, ignoring case. Another 4xx during slowdown extends it by five minutes. Other domains and stricter per-broadcast limits continue independently.

Retries use the ordinary sending queue, including consent checks, broadcast limits and domain slowdown. The next send may occur later than its due time. Changing the recipient address or withdrawing consent prevents retransmission. Previously finished deliveries keep their recorded outcomes after upgrade.

The async service refreshes the two SMTP retry counts on its regular report, at most once per minute. Last retry count shows the time of that snapshot. Before the first sample, both values are unavailable. If reports stop, the monitor retains the last sample and shows the service warning. Check Delivery log for individual SMTP outcomes.

The retry counters open delivery details for administrators who have read access to Delivery log, normally through Customer Marketing. Administrators with monitoring access alone can still read both totals.

Upgrade the Odoo addon before deploying the worker with acceptance-code reporting. For older emails the upgrade imports the most recent attempt that can be identified from retained delivery data. Earlier replies and missing timestamps cannot be recovered. An unconfirmed attempt can be updated by a late receipt for that same send.

Daily ramp is optional per broadcast. It uses UTC calendar days independently of recipient-local scheduling. The first authorization of a new sending day checks the previous active day. Each distinct email attempted that day counts once, including retries. If the percentage with at least one 4xx is strictly above the configured threshold (default 5%), the limit stays at the same stage. Unresolved or missing results also hold growth. A healthy day advances one stage, including after a pause. Retries do not consume new daily places. The minute limit and domain slowdown still apply to every attempt.

Read the refusal percentage as the share of distinct emails attempted on that UTC day that received at least one 4xx. For example, two 451 replies and a successful retry for the same email count as one email with a refusal. A blank percentage means there is no sample yet. On upgrade, the history includes the active or final day and the preceding decision if retained.

For follow-ups, the source must have a captured audience. Open and click conditions require tracking. A missing link tracker excludes the email from a no-click reminder. Confirm that engagement events have reached Odoo before selecting a time-sensitive audience.

A broadcast goal uses exact, case-sensitive text matches on top-level event properties. A missing property fails the match. The default window starts at SMTP acceptance, including for upgraded broadcasts. Open and click goals require tracking, and click goals require a trackable link.

The service updates daily volume with the existing minute summary. Completed broadcasts reuse their final volume. Older emails without a recorded attempt start time cannot be assigned to a day.

Broadcast A/B tests use the regular service summary and claim cycle. Allow time for sample retries, local schedules, pacing, summary refresh and queued tracking. The observation period runs in wall-clock time, including pauses. While paused, winner selection and new sends wait for resumption. Remaining recipients keep their original earliest send times and pass the usual consent and rate checks. A conversion must meet the goal and occur by the test deadline to influence selection. Later conversions still appear in overall results.

Significance testing is optional per broadcast. The fallback defaults to A and the extension defaults to zero. Set up to 525600 extra minutes before confirming. The service compares the two groups only at the planned cutoffs. An extension starts at the original deadline, even when the queue drains late or the broadcast is paused. It gives the same recipients more time to respond. It does not add test recipients or extend the conversion goal window.

## Audience refreshes

Customer Marketing can read the Data Index and membership history. The delivery service updates these through its private worker account. Upgrade the addon and worker together. The catalog checks for changes every five minutes. New segments normally enter the queue within 30 seconds. Counts can lag behind while the worker drains a backlog. A missing count means the first observation is pending.

Check **Data Index** → **Refreshed at** and **Segments** → **Last count**. If stale, verify worker connectivity and look for audience refresh retries. Live preview and enrollment still use the current filters. Protect key and event names as metadata. Sample values are masked, but the names themselves are visible to marketers.

## Shared email design

Customer Marketing users can manage **Brand styles**, reusable components and translations. Choose six-digit hexadecimal colors, a font and a width of 360–800 pixels. Use fixed public HTTPS addresses for image and button components. Changing a brand or component affects drafts across the workspace. Publish a new campaign to use the changes for future sends.

Map the template language attribute to a contact field containing a language code, for example `locale` with `pl_PL`. Provide translated content explicitly. Test the default and each translation with synthetic subscribed contacts. Historical deliveries without a stored template and language are absent from language totals. Mailpit tests created with the new editor count as deliveries.

## Transactional API

Grant the service integration the `transactional` scope. Its private Odoo account needs Customer Service Ingress and Customer Email API Sender. Send JSON to `POST /api/v1/transactional` on the email service with the integration’s bearer token.

```json
{
  "template": "order.confirmed",
  "recipient": "customer-42",
  "request_id": "order-598",
  "data": {"order": "598"}
}
```

Use a published template key and one existing profile’s external ID. The optional `data` object supplies values for this message only. Use a unique `request_id` of 1–200 characters across all send integrations in the database. Repeat the same ID and body on retry.

HTTP 202 confirms queuing. Follow the `Location` URL with the same bearer token until the receipt is `applied` or `rejected`. A repeat returns the existing receipt with HTTP 200. Changed content under the same ID returns HTTP 409 while the receipt is retained. An applied receipt includes the internal request number and `enrolled` count. Check Delivery log and Mailpit for delivery.

## Global marketing limits

Under **Email service**, set per-contact limits over the previous 24 hours and seven days, plus a minimum interval in minutes. Each zero disables one rule. All three default to zero. For example, set 1, 3 and 480 for at most one email in any 24 hours, three per week and an eight-hour minimum gap. Existing per-step caps still skip an email when reached.

Choose to skip immediately or wait for the next available slot. The maximum wait starts with the first deferral and defaults to 48 hours. Changes apply at the next authorization and do not wake deferred emails early. Transactional emails neither consume nor wait for marketing slots. Consent, topic checks and transport limits still apply.

## Publication, links and campaign controls

Customer Marketing can maintain the common snippet library, publish templates and manage campaign states. Keep secrets out of snippets, URLs, tags and shared fields. The marketing workspace is shared across marketers in this database. For record triggers, the publisher shares the source ID, name, watched field or relationship and any explicitly added fields, including previous values for that recipient. Confirm permission to share them before publishing. Retain the publisher’s access to the selected company and source records.

Upgrade Odoo before the service image. Retain the private RPC key, public HTTPS service origin, tracking volume and Mailpit route. Stop checks run on the private service’s normal admission poll. Watch Status history and review unresolved approvals or ambiguous SMTP outcomes if a campaign remains in Finishing. Do not retry an uncertain SMTP handoff blindly.

Link previews and Review run locally. Neither screen verifies whether a remote service is online. Exclude signed URLs from rewriting. Keep the SQLite tracking catalog and Odoo in the same backup set to preserve redirects, query strings and measurement history.

## People CSV permissions and limits

Customer Marketing users can import up to 1,000 data rows, 32 columns and 2 MiB per file. Use UTF-8 with commas, semicolons or tabs. Use a unique header for each column. The wizard accepts text and individual JSON values. Keep secrets out of the source file, including ignored columns. Each user can access only their own temporary files and column mappings.

Export also requires Odoo’s export permission. Each download contains up to 10,000 visible profiles, four standard columns and up to 28 requested attributes, with a total limit of 10 MiB. Segment membership includes unsubscribed profiles unless you select **Only subscribed profiles**. Spreadsheet formula prefixes are escaped with an apostrophe. Review these cells before reimporting a file. Download files before closing the wizard and handle them as personal data.

## Connect a profile source

1. Enable the `identify` scope only for a trusted source that may update people across this database. Create a separate private Odoo account per source with **Customer Service Ingress** and **Customer Profile API Writer**. Keep the same integration identity and Odoo user when rotating keys.
2. With the service bearer and `application/json`, send `POST /api/v1/identify` with `{"request_id":"sync-1","external_id":"profile-1","email":"ada@example.test","name":"Ada","attributes":{"plan":"trial"}}`. Use an unused test address for creation. Later updates may omit the email. Use a fresh opaque request ID for each change. Keep secrets and personal data out of request IDs.
3. HTTP 202 confirms queuing. Poll the URL in `Location` with the same bearer until the status changes from `queued`. After `applied`, check the profile before sending dependent events. For `rejected`, check the external ID, address and attributes. An existing address cannot move between profiles. Retry a lost response with the identical body. HTTP 409 means the same ID was used with different content. Compare the original request before resubmitting.
4. Back up the spool and Odoo together. Completed receipts expire after seven days during subsequent processing. Both systems retain replay keys and hashes. Drain pending requests before disabling the scope.

## Record trigger access and delivery

Publish from a named internal marketer account with read access to the source records and the intended company. Link each profile to its Odoo contact. Contacts are available by default. Sales, CRM, Accounting, Purchase, Inventory, Project, Events and Helpdesk sources require their respective apps. The accounting source covers customer invoices. The service checks the publisher’s current rights and company again. Removing access or changing the recipient link can end an active journey.

Run the existing email service for admission, date checks and exits. New change triggers observe stored Odoo changes from their start time. They do not import historical changes. Record date triggers also check existing records and repeat the scan about every 15 minutes. To verify the setup, change a test contact’s city, inspect the participant path and check delivery to a subscribed `example.test` address in Mailpit.

## Supply goal amounts

Send a unique external event ID for each purchase. Reuse that ID on retries. Map two separate top-level event properties to the amount and currency code. Use a nonnegative decimal number or a plain decimal string with a period and no separators. Send the goal currency code with every event. The service rounds each amount to the currency increment and performs no exchange conversion.

The existing summary worker updates goal results and attribution details. Open the report to request a refresh and check **Goal updated**. If the total looks low, inspect **Events without revenue** and check the recorded event name, window, properties and currency. Separate campaigns may credit the same purchase.

## Newsletter scheduling

The delivery service checks the calendar once a minute. A marketer with access to the selected company must start or resume the schedule. Lost access or a template validation error pauses it. Correct the problem and resume. Issues more than an hour late and issues overlapping an unfinished broadcast are skipped. Check **Issue history** before restarting a paused broadcast.

## Configure transactional PDF reports

Use a named internal **Customer Marketing** user with permission to print the document in the selected company. The contact report is included. Install Sales for orders or Accounting for invoices and credit notes. Verify that Odoo can print the chosen report with its PDF engine and load report assets. Upgrade Odoo and the delivery service together before enabling attachments.

For a template using the default key, send `"data": {"report_id": 598}` with the usual transactional request. Replace `598` with the Odoo record ID. The integration cannot choose a report or upload files. Each email supports one PDF up to 2 MiB. Check the receipt for rejection and the delivery log for later errors. Verify the contact link, matching email, document state and publisher’s permissions. Rendering errors retry after 1, 5 and 15 minutes. A fourth failure stops the send.

## Public page languages

Activate the languages your team edits in Odoo. Translate the shared header and footer under **Email service → Public form layout**. English, Polish and Russian controls ship with the module. Other activated languages use the module’s translation catalog and fall back to English for missing text. Reserve `lang` for language selection on new links.

Upgrade the addon before the matching service image and keep the SQLite volume. Allow about 30 seconds for the form catalog to refresh. Test a Polish signup with an `example.test` address. In Mailpit, check that the `Content-Language` header matches the `lang` parameter in the confirmation link. Follow the link to confirm signup and verify the preferences page. A changed title, introduction or field definition can invalidate pending confirmations for the affected language. Editing colors, logo, header or footer preserves them.

## One-click unsubscribe

Upgrade the addon and service together. Keep the existing public preferences prefix routed to the service. In Mailpit inspect the raw marketing message for `List-Unsubscribe` and `List-Unsubscribe-Post`. Treat the URL as private. On a synthetic test contact, send the form value `List-Unsubscribe=One-Click` by POST to that URL. Confirm that email is disabled, topics remain selected and consent history has one withdrawal even after a retry. The Mailpit setup has no DKIM signing and does not guarantee that a mail app displays an unsubscribe button.

## Workflow simulator and use cases

The **Customer Marketing** group can open both tools. Simulator queries use the current user's read access and the configured company. For a published query, the stored publisher must retain access as well. If the query is unavailable, check the selected fields, company and access to Sales, contacts or collections. Use a test contact and sample values when sharing a screen.

The simulator runs inside Odoo and needs no worker, SMTP account, or public endpoint. A scenario exists for the current view only. To verify transport separately, keep a test database connected exclusively to Mailpit and use the explicit test-send operation. The **Use cases** page reads the installed module's guide in the user's language with English as fallback. The language selector reads the bundled guides even when Odoo has only English enabled.

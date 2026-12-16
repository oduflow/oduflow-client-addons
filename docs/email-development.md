# Email development

Open OduCustomer in the Odoo 20 test workspace. The sample campaign Oduflow · welcome series shows email and wait cards, deliveries and current participant deadlines. The first test mailbox contains only synthetic data.

## Acceptance checks

1. Create a synthetic subscribed profile and a manual or dynamic segment. Preview the audience.
2. Create an email template and insert {{name}} in the subject and body. Select a preview profile and choose Send to Mailpit.
3. Build a campaign with two emails and four waits. Include a random wait of 1–600 minutes and a long wait of 1,438,560 minutes. Compare persisted UTC deadlines before and after restarting the service. Use zero-minute waits for quick end-to-end testing.
4. Use the internal Mailpit API to verify the envelope and personalized content. Open the preference link from a captured message and turn off email. Verify consent history and the subsequent dispatch decision.
5. Exercise delayed work, repeated events, worker-only authorization and abandoned claims with run_odoo_tests on Oduflow. Use synthetic load fixtures in a rolled-back transaction. Check campaign, profile, template, segment and delivery forms using agent-browser and close it after testing.

See the [technical contract](../specs/email-runtime.md), [deployment overview](../addons/oducustomer/deploy/README.md) and [operational record](../log/2026-12-06-oducustomer-20-email.md).

## Verify tracking with Mailpit

Send a template containing a static absolute link to an example.test profile. Read the resulting MIME HTML from the internal Mailpit API. Request the open pixel and the click URL twice. Confirm a GIF response and a 302 to the original destination. The Engagement tab should show two requests for each target, while the campaign list should show one opened and one clicked email. Verify that HEAD requests do not increment the counters.

For API acceptance, publish an API request campaign targeting a synthetic segment. Call the JSON-2 send endpoint twice with the same request key, then once with a new key. Check that the first two responses share an ID and that Mailpit captures only two messages overall.

## Verify email variants

Create a synthetic-only segment and publish one email step with distinct A and B templates. Retrieve the messages from Mailpit, match each envelope to the assigned variant, and compare the captured subject, HTML and destination. Fetch the open pixel from each message and repeat clicks on one variant. Compare the campaign's A/B results with the number of distinct accepted emails for each variant.

## Verify the performance report

Use the existing twelve-message A/B fixture. In Reports, apply the send date and compare the campaign's accepted count with the twelve synthetic Mailpit envelopes. Open the clicked count and confirm seven delivery rows. Compare the downloaded CSV with the displayed campaign row and weighted totals. An empty date range should show an empty state without sending additional email.

Save the applied period under a test marketer, reopen it in a fresh session and compare the dates. A second marketing account should see its own list. Delete the test preset and verify that the displayed metrics remain available.

## Verify shared design blocks

Create a greeting containing {{name}} and a signature, then place them before and after the message body. Compare the personalized Preview tab with the HTML captured by Mailpit for a single subscribed example.test profile. After publication, edit a block and compare the updated draft preview with the original published revision. Exercise both variants when testing an A/B step.

## Verify a visual branch

Use a segment with two subscribed example.test profiles. Add an invitation with a tracked link, a two-minute wait, a click branch and two different follow-up emails. Connect Yes to the guide and No to the reminder in Workflow designer. Set both follow-ups to finish. Publish the campaign, retrieve the invitations from Mailpit and request only one tracked link. Confirm both participants are waiting and restart the async worker. After the deadline, compare each participant's View path with its two Mailpit envelopes. The clicked invitation gets the guide and the other gets the reminder. An additional worker poll must leave the capture count unchanged.

## Verify Wait Until and Time Window

Use two new subscribed example.test profiles in a manual segment. Set Wait Until to two minutes and select the tracked invitation under Specific email. Route a match through an open Time Window to the guide and the timeout to a reminder. End both routes after their email. Publish, read the two invitations from the internal Mailpit API and request only the first recipient's tracked link. Confirm that the guide arrives before the other participant's recorded deadline. Restart the delivery service while the second participant is waiting. After that deadline, check for one reminder and compare both participant paths with the four envelopes.

For a separate calendar check, place Time Window before a test email for one synthetic profile. Choose a start day of today and a local opening about two minutes ahead. Before opening, inspect the waiting participant's UTC due time and verify there is no delivery. After opening, compare the Mailpit capture timestamp with the local interval. The tests in the module cover spring-forward, fall-back and overnight boundaries.

## Verify named routes

Create an API-triggered campaign for a manual segment of synthetic example.test profiles. Use a Multi-Split on a profile attribute with overlapping comparisons and a fallback. Send the first route into a two-path Random Cohort, and connect the remaining paths to different terminal emails. Give each terminal email a distinct subject.

Submit two audience requests with different keys and retry each with its original key. Compare Mailpit envelopes by address and subject against the recorded paths. Check the first matching route for overlapping rules, the fallback for a missing attribute and the same cohort on both enrollments. The mailbox should contain one envelope per enrollment. Exercise exact percentage boundaries with the module tests.

## Verify email controls

Use two new example.test profiles in a manual segment. Subscribe only the first to a dedicated test topic. Create a workflow with a review email, a suppressed email, a topic-specific email, an email capped at one per 24 hours and a final automatic email. Give each a distinct subject. After scheduling, verify two drafts and zero matching Mailpit envelopes. Approve the first draft and skip the second as a marketer. Compare each Mailpit envelope with the corresponding delivery record. The first profile should receive the approved email, the topic email and the final email. The second should receive the capped email and the final email. Check all skip reasons and verify that both participants completed.

## Verify a path experiment

Create a manual segment of subscribed example.test profiles and an experiment with a no-email holdout, a single-email path and a two-email path. Give each message a unique subject. Record the goal event for a profile before publishing. Schedule the campaign and reconcile each participant's path with the actual Mailpit envelopes by address and subject. There should be no holdout envelopes and no conversions from the earlier event. Record named goal events for known profiles on all paths, including the holdout. Retry an event ID and send a second distinct goal event for the same profile. Verify unique converted counts, pending windows, rates and percentage-point differences on Path experiments. The module tests cover re-entry and the exact expiry boundary.

On the Odoo 20 test environment, campaign 648 demonstrates a winning email path and campaign 649 a winning holdout. To verify a rollout, compare first-time and returning profiles in the journey log, the Rollout column in Path experiments, and per-recipient messages in Mailpit. The December 7 deployment journal records the observed counts.

## Verify journey attribute writes

Run two API enrollments for one synthetic profile with the same initial interest and distinct request keys. Place Wait Until after an invitation, with a tracked click leading to Set Journey Attributes. Preserve the previous interest in one assignment and set the new interest in another. Connect both the assignment and timeout to Multi-Split on the journey interest. Open just one enrollment’s tracked invitation link from Mailpit. Check the two paths and compare the individual subjects with both enrollments. Campaign 731 on the development stack contains this example and 732 is an editable draft.

## Verify an event-triggered follow-up

Publish a follow-up email campaign for an isolated synthetic segment using a unique event trigger. Publish a source API campaign with a conditional Send Event step targeting the current participant. Submit two synthetic profiles with different interests and replay the matching request with its original key. Compare the source visits, profile event properties, follow-up entry event and Mailpit captures. Preview the event using the matching enrollment and verify that the event count stays the same. Development campaigns 872 and 871 contain the source and follow-up. Campaign 873 is an editable example.

## Verify automatic experiment decisions

Use a synthetic segment, distinct Mailpit subjects and independent goal names for three campaigns. Arrange a treatment lead, a holdout lead and a tie. For accelerated development checks, shift only the dedicated synthetic first visits and goal timestamps to complete a measurement window. Keep the enrollment deadline and the service evaluation on the real clock. After closure, check a late entrant, the decision evidence, re-entry and the exact per-address subject counts for first-time entrants. Campaigns 1024, 1026 and 1027 on the development stack contain these cases. Campaign 1025 is the editable example.

## Verify an ordered Wait Until

Campaign 1296 sends an invitation to four synthetic workshop profiles. Verify that each reaches the wait, restart the worker and confirm the same deadlines. Register one, visit the invitation’s tracking link for another, and record both registration and a programme request for a third in one transaction. Allow the last deadline to expire. Compare participant paths with Mailpit by recipient and subject. Draft 1297 is the editable copy.

## Verify trigger-relative waits

Campaign 1411 uses eight synthetic profiles. The entry events use two representations of the same instant, an elapsed target, a future cancellation, missing and malformed fields, a target beyond the timeout and an after-event follow-up. Verify the persisted deadlines across a worker restart. Reconcile Mailpit messages by address and subject, checking that the timed messages arrive at or after the expected UTC instant. Campaign 1412 is the editable copy.

## Verify per-email tracking

Campaign 1534 sends all four tracking combinations to a synthetic recipient. Campaign 1535 turns off tracking for the whole campaign. Inspect the HTML returned by the internal Mailpit message endpoint. Request only the Odoo pixel and tracking link found in each message, keeping redirects disabled. Check the original destination and preferences link, then reconcile per-delivery tracker kinds and counts with the campaign totals. Drafts 1536 and 1537 contain the editable examples.

Campaign 1602 verifies public service tracking with Mailpit. Check the URL hostname, GIF, destination, GET versus HEAD behavior, and aggregated Odoo counts. Check historical links through the Odoo-host ingress rule. The worker image also runs a loopback-only burst test against an unavailable and then recovering API. See the [service deployment overview](../addons/oducustomer/deploy/README.md).

For the service-only recipient and integration checks, use the [public boundary decision](../specs/public-service-boundary.md) and the December 7 deployment journal. The retained Boundary QA public service campaign uses only boundary-qa@example.test in Mailpit.

To verify elapsed paths, send an invitation to three synthetic profiles. Place its click path above a two-minute elapsed path with a four-minute shared timeout. Follow the first invitation link from Mailpit, unsubscribe the third profile and restart the service while the second is waiting. Check for one confirmation, one reminder and no follow-up after the unsubscribe. Place a Manual Segment Update before the confirmation and inspect the resulting membership and participant path.

For entry-filter verification, publish a Profile event campaign targeting three synthetic profiles and require plan to equal pro. Submit a matching event, a basic plan, an event without a plan and a later upgrade of that same profile through the public service. Replay the upgrade ID. Verify four applied event records, two journeys linked to their first qualifying events and exactly two messages in Mailpit.

To verify Create or Update Person, publish an event-triggered workflow for a subscribed synthetic payer. Copy the event plan onto that payer, remove an obsolete key, and create a second profile from a billing ID and email in the event. Publish a segment-triggered campaign restricted to the synthetic IDs, example.test addresses and the new plan. Submit the same event twice through the public service. Verify one welcome for the payer in Mailpit, zero messages for the new unsubscribed contact and one recorded visit per action.

To verify tracing, enable Trace campaign on a scheduled campaign and Trace contact on a separate synthetic profile. Exercise a branch, a Wait Until on a previous invitation click and a downstream Send Event through Mailpit. Include an untraced control in an untraced campaign. Compare Odoo and worker OC_TRACE records by trace_id, check service SMTP outcomes by delivery_id and verify the traced contact follows a second campaign without enabling that campaign's switch.

For timed tracing, click 30 min on each synthetic fixture and verify a deadline half an hour from server time. To exercise expiry in a short run, shorten only these fixture deadlines and keep one form open. Confirm it switches to Off, submit another event, and compare Odoo observations, worker SMTP logs and Mailpit deliveries on both sides of the deadline. Distinguish delayed mirrors by their original observed_at and trace_id.

To verify Batch Update, trigger a single enrollment against a segment larger than one 25-profile page. Use a second event campaign restricted to two synthetic recipients. Replay the initiating event, inspect the source visit totals, check one event per eligible target, and compare the two captures in Mailpit. In People inspect the six tabs, change a custom attribute, filter Sent and Activity, and open a journey path.

For attribute history, edit a key on an unsubscribed synthetic contact and check both columns after adding, changing and removing it. Include a JSON null to distinguish a stored null from a missing key, and open a names-only entry saved before the upgrade.

To check attribution, edit a key as a marketer, then run a data-only event campaign with a person step and a batch step touching that contact. In Attributes verify the user, campaign link and the published number and label of each step. An older change should still display its recorded account.

For waiting contacts, enroll two synthetic profiles in Wait Until, followed by an email and a fixed delay. Open the first count, check both rows, open a contact, and check the empty delay list. Release one person with a profile event through the public service. Confirm the email in Mailpit, refresh the diagram and verify one contact at each wait. Repeat enrollments of one contact at one step count once.

For branch counts, use a data-only campaign with a Yes/No decision and a Multi-Split whose outputs converge. Enroll synthetic contacts covering both binary outcomes, a named match and the fallback. Leave one output empty. Open each count and compare the contacts by name, then open a contact from a row. Check repeated enrollments of one contact through both the same and different outputs in the module suite.

Check Wait Until counts with a single-condition wait feeding a named-path wait. Use synthetic profiles that match immediately, stay on each wait through its deadline and leave one named path empty. Refresh the diagram and open each output. Confirm that each timeout lists only its own contacts and that Mailpit captures the reminder for the intended example.test recipient.

For Random Cohort and Path experiment, point two cohort paths to the same experiment and leave a third cohort empty. Enroll synthetic profiles covering both groups and both experiment arms. Choose the holdout as winner and enroll one more profile. Verify every output list, open the new contact from the holdout, compare the diagram with the original assignment and rollout counts, and check that Mailpit received only the treatment emails.

Check the observed percentages on a published diagram against the distinct contacts in each output list. Include a step reached by a subset of the campaign, a fractional share, an empty output, a step with no passages and a profile taking different outputs on re-entry. For cohorts compare the configured allocation in the path name with the observed share beside the count.

Verify the diagram first shows pending figures, then a timestamp from the running worker. Use two synthetic contacts and capture both messages in Mailpit. Request the same pixel twice and two distinct tracked links for just one contact. After export and the next refresh, check two accepted, one opened and one clicked, both at 50%. Verify all three contact lists, tracking disabled on a second step and the existing branch counts.

Exercise all three delivery outcome counters on a synthetic manual-review Email step. Approve one example.test delivery through Mailpit, skip one during review and report simulated failed and unknown outcomes for two isolated fixtures. Open each nonzero count and verify the contact, outcome time and recorded reason. Check that a card with no such deliveries omits all three rows.

For date enrollment, use example.test profiles covering a matching date, another date, missing data and an opted-out match. In Chrome set Before the date to three days and publish the campaign. Check that the normal worker admits only the consenting match and that Mailpit captures the reminder once. Automated tests cover multiple pages, timezone midnight on a DST transition, changed attributes, duplicate prevention, topic and segment exclusions, and future starts.

For recurring date campaigns, run the date admission page with a simulated earlier calendar day, then change the synthetic profiles to a second renewal date due today. Unsubscribe one between renewals. Check for two Mailpit messages for the continuously subscribed profile and only one for the other. Replay both dates, reopen Participants and verify that each contact/date pair appears only once.

Check event frequency by posting two paid orders for one synthetic profile, replaying the first ID and posting an order that fails the entry filter. Hold both qualifying journeys at a Wait step. Verify the event IDs in Participants and the two distinct order numbers in Mailpit subjects and text. Emit the triggering event again from the workflow and verify that the event is recorded without another journey.

To verify recurring segment entry, publish separate manual and attribute-based campaigns with distinct synthetic contacts and subjects using the Mailpit SMTP server. Confirm one initial message per contact. Remove and restore membership before the next worker poll, restart the service and verify exactly two captured messages per contact. Leave again, withdraw consent, return and renew consent while still inside. The capture count should stay at two. In Participants check entry numbers 1 and 2, timestamps and separate completed paths.

To verify exit on leaving a segment, publish a one-minute wait followed by an email for three synthetic members, with recurring entry and the exit option enabled. Leave one contact in the segment, remove the second and remove then restore the third during the same wait. Expect one Mailpit message for the first contact, none for the second and one from the new journey for the third. Inspect the two exited paths for their departure times and reason. Verify the default separately with the module tests.

For the exit-step drill-down, park three synthetic contacts on a named Wait with recurring segment entry and exit on departure enabled. Remove two, return one and let that new journey reach the wait before removing the same contact again. The saved minute summary should show two exited contacts, with one and two exited journeys in the drill-down. Open a row to reach the contact. Verify the step name and number in View path and one reminder for the remaining contact in Mailpit.

To verify overlapping exit reasons, let one synthetic contact leave the segment, re-enter and then reach the campaign goal while parked at the same Wait. Remove a second contact, withdraw consent for a third and leave a fourth eligible for a reminder. Verify three distinct exited contacts, two segment departures, one goal and one consent withdrawal in the saved summary. The returning contact should occupy one row with both reasons and two exits. Mailpit should capture only the fourth contact’s campaign reminder.

Verify the reason drill-down on a segment with a repeat exit. Compare the minute summary’s count of distinct contacts with the individual journey rows, verify the exit times, and open the paths for both entries of the returning contact. On a campaign with goal and consent exits, check that each reason opens only its matching journey. Compare the Mailpit message IDs before and after navigation.

For re-entry spacing, publish two recurring segment campaigns with distinct Mailpit subjects and the same manual segment, one set to seven days and one to zero. After both initial messages arrive, remove and restore the contact twice before the next worker poll, then add a new contact. Expect one versus three messages for the returning contact and one initial message from each campaign for the new contact. The module tests use synthetic membership timestamps to check a return one second before and exactly at each seven-day boundary.

To verify skipped returns, open the test contact in People → Activity. After another rapid return, check for one Repeat entry skipped row linking to the limited campaign and compare its deadline with the first qualifying entry in the user’s time zone. In Mailpit compare matching message IDs before and after the return. Only the zero-interval campaign should add an email.

To verify contact time zones, place Time Window before Email in a campaign with an isolated manual segment. Set Contact time zone and fallback Europe/Chisinau. Add four synthetic contacts with Europe/Chisinau, America/New_York, a missing timezone and an unknown zone. Choose a window already open in Chisinau that will open in New York in a few minutes. Save the step, schedule the campaign and inspect Mailpit before and after the stored New York UTC deadline. Expect three messages first, followed by one for New York.

In the Time Window editor choose Preview for a contact. Compare New York with contacts using a missing or invalid timezone. Check the applied rule and the local and operator-zone passage times. In a draft confirm there are no journeys or deliveries after preview. Compare Mailpit IDs before and after viewing a published window.

Test a published signup form with a new example.test address and an existing unsubscribed synthetic contact. Map required Company and optional Role to contact attributes. Verify that only confirmation mail is captured before confirmation, including after opening the link. Confirm and replay, inspect profile attributes, consent and journey counts, and compare the two message subjects per address in Mailpit.

Submit a test registration before changing its design. Edit a color via the picker and a second color via hex, check the live Odoo preview, then save. After catalog refresh inspect the public computed colors and open the original confirmation link from Mailpit. Check the form override on the signup and success pages, and the shared header and footer on preferences.

Upload a temporary PNG in Email service and map utm_campaign to campaign_source on a synthetic form. Open two tagged links, confirm the example.test addresses through Mailpit and check their distinct campaign_source values in People. Verify that signup, confirmation and preference headers load the cached image and that the signup and confirmation screens omit the source field. Restore the original shared logo after testing.

Exercise signup attribution with a two-minute wait, a Branch testing whether the entry source exists and a Multi-Split testing its value. Submit spring, partner and untagged links to the same synthetic form. Confirm the three addresses through Mailpit, then remove or replace their current campaign_source while they wait. Check the original tags in People → Journeys and compare each recorded route with its terminal email subject in Mailpit.

Check Source statistics with two spring registrations, one partner and one untagged registration. Leave one spring registration pending. Gate two form-triggered campaigns by a topic held by the other spring contact and the untagged contact. Check all four confirmation messages before confirming three addresses. In Mailpit verify two campaign messages each for the two eligible addresses, then compare their journeys and the three source rows in Odoo.

To verify per-source rates, submit three registrations under one new tag, confirm two and make only one eligible for the topic. Compare the three confirmation emails, two successful confirmations and campaign mail for the eligible contact against 66.7% and 50% in Odoo. A separate submission left pending must show 0% confirmed and a dash for the campaign rate.

For a workflow-copy smoke test, publish an API-triggered source and use a separate audience draft containing only example.test contacts. Give an invitation step its own topic. Copy the invitation, a status Branch, an ordered Wait Until and the two follow-up emails. Leave the timeout destination outside the selection. Compare the copy dialog, the published source, each recipient’s journey path and the Mailpit subjects. A topic subscriber should receive the invitation and ordinary follow-up. A contact subscribed only to the campaign should receive the alternative email.

For an end-to-end Query Objects check, configure a latest-event lookup filtered to purchase and store its external ID in a journey attribute. Branch on the attribute’s existence and use distinct Mailpit email subjects. Give the first subscribed example.test profile two purchases and the other an unrelated event. Verify the newest event in the contact preview, the two distinct journey outcomes and one message per recipient. For a Sales integration check, use a separate Odoo 20 database with sale installed. Include an older confirmed order, a newer quotation, a different partner’s order and an order hidden by the publishing user’s sales rules.

To verify amount-based routing, store the latest confirmed Sales order total as a journey attribute. Use a Branch threshold of at least 100, followed by ordered Multi-Split paths 100 through 150 inclusive, over 200 and All others. Verify a recipient per boundary, a fraction immediately outside the range, a larger order and a participant without a matching order. Compare actual path records and per-address Mailpit subjects. The Sales scenario can run on a disposable internal network with its own PostgreSQL, Odoo 20, worker and Mailpit.

For an email personalization smoke test, store a confirmed order’s total under last_order_total with Query Objects. Use `{{journey.last_order_total}}` in the subject, message paragraph and shared block. In Mailpit read the raw message and decode the MIME subject and HTML body. Check an ordinary fractional total, a zero-price order and a contact without a matching order. In a Sales-free stack, Set Journey Attributes can supply the same values.

For the Preview check, admit the same subscribed example.test contact twice with distinct purchase references. Capture a confirmed order total of 125.75 and then 0.0 in the respective journeys. In Email templates → Preview choose the contact and switch between the two sample journeys. Check the rendered subject, paragraph and shared block after each selection and click Send to Mailpit once per selection. Compare each decoded MIME subject and each authored HTML paragraph to the corresponding preview. The source journeys retain their original state.

Check currency formatting with two confirmed orders for the same participant in a Sales-enabled Odoo 20 database. Use EUR 1234.5 and JPY 0, select Total amount and enable Save order currency with the total. Set the profile locale to ru_RU, then use the money filter in the subject, paragraph and shared block. Compare each sample preview with the decoded campaign delivery and its separately captured test send in Mailpit. The expected values are 1 234,50 € and 0 ¥. Verify the raw amount is still numeric in each source journey.

Check an itemized confirmation with a Sales order containing a discounted taxable item, a fractional quantity, a free item, a section and a note. Capture order items in Query Objects, then change an order line description after capture. Compare the four cells of every row in the Chrome preview, normal Mailpit delivery and Preview test send. Verify order, currency, zero handling, HTML escaping, omission of notes and preservation of the original description.

For an event-number lookup, create two confirmed orders for the same partner before admitting either purchase event. Give them different items and totals, then emit the newer order’s event first. Use an event-triggered campaign with entry for each event, Query Objects by order_number, and an itemized Email. Check both raw Mailpit messages for the sole synthetic recipient, comparing each order number, amount and all item rows. In the query preview switch between the two sample events. Also test a missing number, a duplicate, a different partner, an excluded status and a differently cased number in the Sales-enabled regression suite.

Check Query Objects result paths with one subscribed synthetic buyer, a paid order, a zero-price order and a purchase event referring to a missing order. Connect found to the receipt and empty to Finish. Confirm exactly two messages and their item tables in Mailpit. Check three visits, two distinct branch contact rows and their passage counts (2 and 1). Let the worker refresh the summary and open both path counts in the designer. Both counts are one distinct buyer.

For a recommended-send-time smoke test, capture three tracked emails for one synthetic contact in isolated Mailpit. Request each message’s click URL twice through the worker and wait for private tracking export and summary refresh. Use a second contact in a different timezone with no clicks. Publish an automatic Email with recommendations enabled. Verify one capture from click history and one from the fallback hour, plus a future fallback delivery that stays pending until due. Compare the preview and delivery log with Mailpit capture timestamps. Test skipped and repeated DST hours using fixed UTC arrival times in the Odoo suite.

For an exact-link and collection smoke test, send one tracked invitation to three synthetic recipients through the private worker and Mailpit. Use two links with the same path and different query parameters. Request the guide link twice for one recipient and the supplies link twice for the second through the service. Let the third time out. Check the two Wait Until path names and the Yes/No results of a subsequent guide-link Branch. On the supplies path query a catalog that includes two camera items and an unrelated item. Verify the ordered matching names in the decoded Mailpit subject and body and compare both stored snapshots. Confirm one follow-up per recipient. Inspect the rule picker, catalog and lookup preview in the browser.

For branching Query Collection, admit one synthetic buyer twice with a matching event category and another contact once with a category absent from a populated catalog. Connect found to the email listing the matching names and empty to a fallback email. Compare all three MIME subjects and bodies in isolated Mailpit. The service-maintained diagram should report one distinct contact and 50% on each output. Open both counts to verify two passages for the buyer and one for the other contact.

## Verify conversion for a specific email

Use two Email steps with a purchase goal and a one-minute window. Send the first offer to three synthetic Mailpit contacts and also send the second offer to one of them. Submit a purchase for a first-offer-only contact and for the two-offer contact, replaying each event ID. Let the third contact time out and submit its purchase after the window. Verify two distinct Wait Until paths, the Branch result for the second offer and the timeout email. The first card should show one of three contacts and the second one of one. Click both counts and check the corresponding contact names.

For the period report, open Reports, apply the send dates and select the conversion test campaign under Conversion by email. Compare both offer rows with the Mailpit recipients and diagram. Open the following day alone and confirm that a later purchase stays with its original email’s send date.

The [December 9 load measurements](benchmarks/2026-12-09-email-load.md) cover 10,000 and 100,000 synthetic contacts, tracking export, conversion routing, diagram response times and late event application.

To verify Wait Until under load, hold tracking export, capture an open and a higher-priority click, and submit a purchase before the deadline. After the purchase is applied, check that a purchase-only wait matches and that a contact without a purchase takes the timeout. The mixed wait must stay parked until export and take its click path. Verify the three follow-up messages in Mailpit and compare recorded visit and receipt times.

To verify the queue monitor, use an isolated Mailpit campaign and submit a purchase, an unrelated event and a purchase for an unknown contact. Delay the private integration’s write permission while leaving the worker settings poll active. In Email service, verify three incoming events and two purchases, then restore permission. Check that both queues empty, the rolling confirmation counts are two and one respectively, and the known buyer’s workflow email reaches Mailpit. After a minute the rates return to zero.

For the mass-timeout benchmark, fix the same deadline for the 99,000 non-buyers and save it outside the journey before routing clears it. Compare two fresh 100,000-contact databases with the same worker image, connection limits and Mailpit workload. With PostgreSQL commit timestamps enabled in these disposable databases, join each timeout visit to its saved deadline. Odoo's visit creation time is the claim transaction start. Compare the time from deadline to claim, from claim to commit, and from deadline to commit separately. For buyers, also join the purchase commit, service receipt and dispatch trace. Check both decision visits and every Mailpit envelope for every contact.

For the claim-size comparison, group timeout visits by their Odoo transaction timestamp and count the decisions in each group. Confirm the observed maximum and the number of full claims in both runs. In a separate rollback-only check, hold an expanded claim open on one PostgreSQL connection and claim again on another. Verify that the two sets of locked journeys are disjoint.

## Verify workflow diagram zoom

Open a draft with a four-way split. Check the manual limits of 25% and 200%, then click the percentage to restore 100%. Select Fit to width and narrow the window. All four outputs should stay visible without horizontal scrolling. Open an Email card and select a card in Copy steps mode at the fitted scale. In a published campaign, refresh the counts at a manual scale, then fit the diagram and open a branch count to inspect its contacts.

## Verify one-time broadcasts

The [Broadcasts inventory](../specs/customerio-broadcasts.md) records the current Customer.io authoring screens and results. Its first Mailpit acceptance case covers a scheduled audience change, consent at dispatch, repeated claims and reconciliation against the recipient list.

In the December 9 functional check, the historical template subject was preserved after confirmation. The at-send audience contained one original member, one late joiner and a contact who subsequently unsubscribed. The service recorded two SMTP acceptances and one skipped recipient. Mailpit also captured the synthetic preview and an independent immediate send confirmed in Chrome.

For broadcast pause acceptance, hold two synthetic journeys until the first reaches Mailpit. Pause from the form, make both journeys due and poll. Verify the single original capture, resume and reconcile exactly one personalized envelope per contact.

For CSV selection, preview a draft with an uppercase email, a repeat, an unknown email, a shared address and an unsubscribed match. Confirm two matched profiles and one current subscriber. Apply and send to isolated Mailpit. Repeat with a semicolon-delimited external ID file including a case mismatch, a repeated ID and an opt-out. Reconcile one personalized envelope for each expected synthetic subscriber across the two sends.

For recipient-local scheduling, set a local time two minutes ahead of UTC. Include a Tokyo contact, one with an invalid zone and UTC fallback, one in New York and an opt-out. Confirm from Review in Chrome. Check isolated Mailpit before and after the fallback deadline, inspect both personalized messages, and verify that the New York journey is waiting for its later UTC deadline. Exercise DST gaps, repeated times and pause/resume with fixed times in the Odoo tests.

For broadcast pacing, run two private service instances with one Odoo database and isolated Mailpit. Confirm a broadcast for 20 synthetic contacts with a cap of 10 per minute, then confirm an independent uncapped broadcast for one contact. Check that the independent send arrives while ten limited sends wait. Sort Mailpit receipt times for the capped broadcast and verify every receipt is at least 60 seconds after the receipt ten positions earlier. Reconcile all 21 distinct addresses with their personalized messages.

For the broadcast link ranking, capture three personalized messages in isolated Mailpit. Include two placements of the same guide URL, a kit URL differing only in its query parameter, and an unused URL. Request a guide redirect for two recipients and the kit redirect four times for just one recipient, without following redirects off the service. After export and a minute summary update, verify guide (2 recipients, 2 clicks), kit (1 recipient, 4 clicks) and no unused URL in the Results table.

For preview counters, use the same three-message Mailpit check and inspect the captured MIME for an ordinary personalized message without preview labels. In Chrome, open Content and compare the badges next to both guide placements (2 recipients, 2 clicks), the kit (1, 4) and the unused tracked link (0, 0). Verify a mailto anchor has no badge. In the regression suite include more than 20 clicked links and an old top-20-only snapshot.

For SMTP diagnostics, run private Mailpit with --enable-chaos. Use PUT /api/v1/chaos to set Sender to ErrorCode 451 and Probability 100. Dispatch one synthetic email and check the recorded refusal. Reset Sender and set Recipient to 550 at 100%, then dispatch a second. Reset all probabilities to zero, send a third and verify its raw MIME. Compare both exact refusal codes and messages with the delivery list and form. Only the successful control should appear in the mailbox.

Verify adaptive SMTP pacing with two synthetic recipient domains in isolated Mailpit. Enable Chaos for the recipient and stage 451, 550, 450 and 452 replies to the first domain within one minute. Check that the first two 4xx replies leave normal speed in effect and the third enables slowdown. Trigger another 451 and verify the deadline extends. Disable Chaos and admit three recipients from the affected domain plus two from the other domain. Compare authorization and Mailpit receipt times, then schedule two more recipients for after natural expiry and confirm they can be released together. Check the active domain in the administrator’s Email service view.

For retry verification, use a private Mailpit instance with Recipient Chaos enabled. Return 451 on the initial send, then 450 after the one-minute delay. Reset Chaos before the five-minute deadline. Verify exactly one accepted MIME with the original Message-ID and personalized content. A separate 550 delivery should finish immediately. Test the final fifteen-minute deadline, stale receipts and exhaustion with a controlled Odoo clock.

Verify the retry monitor in isolated Mailpit. Capture an empty worker snapshot, force a temporary recipient refusal and pause its broadcast while the delivery waits. Check the next snapshot for one waiting email. Exercise a separate delivery through four temporary refusals, clear Chaos and resume the first broadcast. Verify the monitor updates to zero waiting and one exhausted, with exactly one personalized message captured. A separate permanent refusal must leave both counts unchanged.

For the retry counter links, keep one temporarily refused synthetic email waiting in a paused broadcast. Exhaust a second email and reject a third with 550 in private Mailpit. In Chrome click each number, check the single expected recipient and open the delivery form. Resume the first broadcast, verify one accepted MIME in Mailpit and check that the zero waiting count opens an empty log.

Check the Send attempts tab in private Mailpit. Reject the initial recipient with 451, then reject the retry sender with 450. Clear Chaos before the next retry. Compare every attempt number, time, reply and reason in Odoo with the one accepted MIME. In a separate send force a 550 permanent refusal and check the single history row.

Verify the daily ramp with two broadcasts in private Mailpit. Shift only the fixture’s active UTC day and attempt timestamps across midnight. A clean day should advance one stage. Multiple 451 replies and a successful retry for the same email should use a single daily place and one refusal in the sample. Confirm the next day holds its limit and reconcile distinct recipients with captured MIME.

For daily limit history, compare the rows in Schedule with the same private broadcasts. When simulating consecutive rollovers, move all dates and attempt start times for that fixture broadcast together. Check a 451 hold, a subsequent healthy increase and final-day counts. Repeated refusals for the same email should count once. Check that the open day has no final percentage and that completed history survives reopening the form.

To verify a follow-up, send a tracked invitation to three synthetic contacts in private Mailpit. Use the service URL from the first email to record a click, leave the second untouched and unsubscribe the third through preferences. A no-click reminder for that URL should reach only the second contact. For a seven-day click goal, submit a matching purchase before the click, another SKU after it, then the expected SKU. Expect zero, zero and one conversion respectively. Compare Schedule with timestamped attempts across simulated UTC days. Two 451 replies and a success for one email on one day give one authorized, one accepted and one with 4xx.

Verify broadcast A/B tests in isolated Mailpit with ten synthetic recipients, a 40% sample and a one-minute observation period. Check that the first four emails split evenly. Click one B link twice and verify that B wins with one success out of two. Confirm that six more recipients get B exactly once. Repeat with an open on A and unsubscribe a waiting contact. Expect five more A messages and no email to the withdrawn contact.

Exercise three private Mailpit broadcasts with 12 distinct synthetic recipients each. A single check with 4/4 versus 0/4 selects A. With a one-minute extension, 0/5 versus 4/5 must wait for the second check. Click the last B link during the extension to select B. In a third test, keep 1/5 versus 0/5 through both checks and verify that the configured B fallback is sent. Expect 28 sample emails followed by eight remaining emails, one per address.

## Verify audience, design and delivery policies together

Use an isolated Mailpit and subscribed example.test addresses. Submit a purchase with an amount and check Data Index after a service cycle. Combine a purchase threshold, a nested plan group and no refunds in seven days. Verify the explanation for each profile and compare membership history with the chart after a refund. Keep consent separate from raw membership.

Publish a branded message with a translated button for the free plan and a different block for the paid plan. Set the locale to pl_PL, ru_RU and an untranslated locale on three profiles. Check language resolution, subject, body, link selection and default content in Mailpit. Review desktop and mobile layouts and the per-language totals.

Set one marketing email per day with a 48-hour deferral. Make high and low priority emails ready together for one profile. Only the high priority message should appear immediately. Call the transactional endpoint twice with an identical request, then change the payload under the same ID. Check one receipt email, the replayed receipt and HTTP 409 for conflicting content. Verify the deferred marketing email resumes once after its reservation expires. Restore the fixture or remove the test settings.

## Verify people, automation controls, content and service boundaries

1. Test a base install and one with CRM, Sales and Accounting. Upgrade a copy of the preceding revision. Run the full OduCustomer Odoo tests and service unittest discovery with the service directory on PYTHONPATH. Keep the worker, Mailpit and both data stores on a private network.
2. In People, import a test CSV with two valid rows, an invalid email and two conflicting IDs. Confirm the valid rows explicitly. Check neither profile is subscribed. Prepare an export with two attribute keys. Check another marketer cannot read the temporary records.
3. Link a synthetic opted-in profile to an Odoo contact. Publish a city-change trigger and confirm that exactly one message includes both authorized city values. Reassign a related record and check neither party sees the other party’s attributes. Verify the stop deadline before the poll, loss of segment membership while paused and completion of an authorized send after exit.
4. Use Review with a missing snippet and a malformed token. Fix the template, send a multipart email with a tagged link and a direct exception. Inspect both MIME parts and the Location header without following it. Send a test purchase through the event endpoint, wait for the requested summary and open the attributed row. Replay the request and verify its value is counted once.
5. Check translated signup and preference responses, a weekly schedule, one current issue, an identify receipt and an opted-in transactional PDF. Verify a marketing unsubscribe by POST. Check safe reads, replay after renewed consent and absence of marketing opt-out headers on transactional messages.

## Check the simulator and use cases

Use a private Odoo 20 database and synthetic subscribed contacts. Keep all outbound delivery workers off. Record the initial counts in Mailpit, the delivery log and Journeys. Open **Use cases**, search for `#12` and follow the two balances, purchase and timeout example. In the designer confirm the clock skips the two-hour wait, the right-hand timeline and highlighted outputs agree, the alternate path is dimmed, the text preview is readable and the campaign returns to editing on exit. Repeat for an immutable published revision. Verify that consent, attributes, events, arm counts and delivery counts are unchanged.

Run the Odoo test tags `/oducustomer:TestSimulation,/oducustomer:TestSimulationActions` with and without Sales. Run `/oducustomer` for regression coverage of published waits and experiments. In a browser check that English, Polish and Russian each display 45 examples and 11 topics, including a search with no hits. The canonical examples and decision history are linked from the [coverage map](oducustomer-use-cases.md).

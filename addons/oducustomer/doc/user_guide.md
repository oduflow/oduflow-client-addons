# Email campaigns

For a practical example, open **OduCustomer → Use cases**. Choose a topic or search for a phrase such as **Wait Until**. Enter `#12` to open the workflow simulation example. Numbers beside topics count matching cases. Select a title to read the steps and expected result, or choose **Expand all** to compare examples. Choose English, Russian or Polish in the page header. The guide language changes for this view only and the selected case number stays open.

## Audience and consent

In OduCustomer → People, add a profile with a unique external ID and an email address. Turn on Email consent only for an opted-in recipient. Choose topics when applicable. In Odoo’s standard import, reuse the record’s Odoo External ID. The dedicated Import CSV wizard matches the profile’s business identifier instead. In Activity, choose Consent to see changes to the email flag and topics.

In Segments, choose manual members or a dynamic rule. Dynamic segments combine email suffix, event and additional profile conditions. Preview audience opens the current subscribed selection. A campaign with a topic also checks topic consent before delivery.

## Prepare and schedule

In Email templates, compose the subject and HTML body. Insert `{{name}}` to personalize them. Choose a test profile on Preview and select Send to Mailpit. The test generates a separate campaign with a delivery record.

In Campaigns, choose an audience, start time and trigger. Current audience creates a one-time enrollment. Enter segment admits matching profiles on periodic checks. Profile event admits matching profiles when the named event arrives. Add ordered email and wait steps. Equal bounds give a fixed delay; different bounds give a random delay in minutes. Use Only after event on a step for conditional execution. Set Exit on event to end a journey when its goal occurs.

Schedule publishes the revision. Open Participants to inspect the current step and deadline. Deliveries shows the outcome of each email. SMTP accepted means the capture server accepted it. Needs review identifies an uncertain handoff. Duplicate a scheduled campaign to prepare a new revision. Recipients change email and topic consent through the preferences link in a captured message.

## Simulate a contact’s journey without sending email

Open a saved draft or published campaign with at least one step in **Campaigns → Workflow designer → Simulate**. This mode requires **Customer Marketing** access. It creates no enrollment, delivery or tracking event, sends nothing to SMTP or Mailpit and leaves profiles, segments and campaign statistics unchanged.

1. Find a **Contact** by name, email or external ID. Set **Virtual start** in the displayed time zone. The clock advances through waits immediately.
2. Supply any trigger values as a JSON object. For a purchase campaign, enter `{"order_number":"SO-A"}` in **Trigger event data**. Other triggers can offer initial journey data, signup source attributes or source record fields.
3. Use **Contact attributes** to try values for this run only. For a **Branch** testing whether points are at least 100, enter `{"points":99}`. Choose **Run simulation** and check **No**. Choose **Edit scenario**, try `{"points":100}` and check **Yes**.
4. To test later events, add up to 20 **Simulated events**. Measure each delay in whole minutes from the virtual start. For example, add `purchase` at minute 30 to test a wait for a purchase.

### Compare a click with a timeout

Use an immediate **Email** followed by **Wait Until** for a click on its registration link, with a 60-minute timeout. Under **Email outcomes**, choose **Clicked**, select the exact tracked URL and enter 10 in **Minutes after email**. Expect the click path ten minutes after the simulated email. Repeat with **SMTP accepted** alone to see the timeout. A disabled tracker or an absent link cannot produce a click.

### Read the result

Select a highlighted card or a timeline row, or use **Play** and the arrows. The numbered badges give the visit order. The step label keeps its original workflow number. A position of 2 / 4 means the second of four visited steps. Check the arrival and departure times, condition results, selected output and **Plain text preview**. **Replay** repeats the same result. **Exit simulation** discards the scenario.

Check **Simulation notes** for assumptions. The run checks consent, campaign topic and event entry filters. It can assume entry outside the audience with a warning. A required approval or unresolved delivery can pause the path. Review the reason shown above the timeline.

The simulator reads existing history and accessible records. Advanced segment rules use saved membership. **Batch Update** considers only the selected contact. Random outcomes are examples. A run cannot predict live queue delays or confirm an actual send.

## Opens and clicks

In the workflow designer, open an Email card and select Tracking. Track opens adds a pixel. Track clicks replaces eligible links with tracking links. Both switches start on. To measure only clicks, turn off Track opens. Turning off tracking at campaign level disables both for every email. The preferences link works in all modes.

Enable Track opens and clicks before scheduling. The campaign list counts distinct emails with a pixel request or a link request. In Delivery log, open a message and select Engagement for the destination, total requests and first and latest timestamps. Loading the image records an open independently of clicking. Image blocking, privacy proxies and automated link checks affect these numbers.

Choose API request as the trigger to publish a campaign for an integration. Publication waits for a send request. The API requests tab shows each request key, its optional individual recipient and the enrollment count.

## Compare two emails

In a draft campaign, enable Track opens and clicks. On an email step, choose the original template and a different template in Variant B. Enter a B share from 1 to 99 percent. For a test of the subject line alone, give both templates the same body. Schedule freezes both versions. Each profile keeps its assigned variant for that step, including later API requests. A small audience can split unevenly.

Open A/B results to compare the two rows for each experimental step. Assigned counts prepared emails. Accepted counts SMTP handoffs. Open % and Click % use accepted emails as the denominator and count each email once per metric. Compare both the percentages and the number of accepted emails. To use the preferred template in a subsequent campaign, duplicate the campaign and edit the draft step.

## Campaign performance

Open Reports and choose the first and last send dates, then click Apply dates. The initial period covers the last 30 calendar days in your Odoo time zone. Each row represents a campaign with at least one SMTP-accepted email whose send attempt started during the period. Later tracking requests update the figures for that send period.

Select an Accepted, Opened or Clicked count to open its matching emails. Each email counts once per metric, including emails with multiple clicked links. The total rates use all accepted emails in the period as the denominator. Export CSV downloads the displayed comparison with campaign IDs and the totals row.

To revisit a period, apply the dates, click Save period, enter a name and click Save report. Select the name under My saved reports to recalculate results for the same dates. Each marketer has a private list and can reuse a name chosen by a colleague. Delete saved report removes the selected entry after you confirm.

In **Reports → Conversion by email**, apply the send dates, then choose a campaign. Each published Email step shows how many distinct contacts had an SMTP-accepted email during that period. A contact who receives the same step twice counts once. The conversion rate divides contacts with an attributed goal event by these recipients. A purchase after the last report date still counts if the email was sent during the period and the purchase falls within its conversion window. A dash indicates a step without a goal or a rate without recipients.

## Reusable design blocks

Open Design blocks and create a named piece of email content, such as a greeting or signature. You can use {{name}} in a block. In Email templates, open the Design blocks tab, add a row and select the block and its position before or after the message. Drag rows to set the order within each position.

Select a test profile in Preview to see the assembled email. Send to Mailpit captures a copy for a subscribed test address. Editing a shared block updates previews and future publications for every template that uses it. Scheduled campaigns keep their published content. Archiving a block hides it from new selections and preserves its existing placements.

## Branching workflows

In a draft campaign, open Workflow designer. Add an email, a wait or a branch. Select a card to edit its name, content, sort order and transitions. For a branch, choose a profile event, an open or a click. Opens and clicks refer to the most recent SMTP-accepted email in this participant's current journey. A wait before the branch gives the recipient time to respond. With no accepted email or matching request, the engagement condition takes the No route.

Use the plus and minus buttons above the diagram to zoom in or out. Click the percentage to return to 100%. Fit to width keeps all branches within the available width as the window changes. These controls are available in draft and published campaigns.

Click Yes or No on the card, then click a later card or Finish. Use Next on an email or wait to connect it to a shared continuation or finish that path. An ordinary step follows the next step in sort order by default. Schedule checks that every step is reachable, transitions go forward, and the two branch destinations differ. To revise a published workflow, duplicate the campaign.

Open Participants and select View path. The path shows the visited steps, decision times and Yes or No outcomes. Each decision is evaluated once. A later tracking request updates engagement metrics and leaves the participant on the chosen route.

## Conditions, Wait Until and Time Window

In Workflow designer, open a card and select Add a line under Conditions. Choose a profile attribute, trigger event attribute, journey attribute, named profile event, segment or specific earlier email. For an email choose SMTP accepted, opened or clicked. Open and click rules require campaign tracking. Group rules by number. Under Match, choose whether all rules in one group must pass or at least one rule in each group must pass. Use Negate to reverse a rule.

On an email or a delay, a failed condition skips the step and follows Next. A branch evaluates the rules when the participant arrives. To give someone time to respond, add Wait Until, enter a timeout in minutes and connect Condition met and Timeout to different destinations. For example, wait for a click on the invitation, send instructions on a match and send a reminder when time expires. View path shows which outcome each participant took.

If you wait for a purchase or for a specific email to convert, a backlog of opens and clicks can be processed after the decision. If any path also tests an open or click, the step waits for tracking received by its deadline so it can choose the first matching path.

Add Time Window before a step that should begin during specific hours. Select the local time zone, opening and closing times and the days on which the window starts. A Friday window from 22:00 to 02:00 includes early Saturday. The closing minute belongs to the next closed period. Use 00:00 to 24:00 for a full day. A participant who arrives outside the window waits until it opens.

## Multi-Split and Random Cohort

Add Multi-Split to a draft workflow to route people by a profile attribute, trigger event attribute, journey attribute or segment membership. For an attribute, enter its top-level key. In Paths, name each row and choose a text, existence or numeric comparison, or pick the segment when splitting by membership. Drag the rows into priority order. The first matching row wins. Choose the All others destination for people who match no row. For example, put the Professional path above a broader rule that matches anyone with a known tier.

Add Random Cohort to divide participants among named paths by percentage. Enter whole positive shares totaling 100, or select Distribute evenly. Keep the same path on re-entry is enabled by default. Turn it off to draw again for each new enrollment. A small audience can have uneven counts even when the shares are equal.

For either card, set a row's destination or select its outgoing arrow on the canvas and click a later card. A blank destination ends that path. In Participants, open View path to see the selected name and the subsequent steps.

## Sending settings for an email

Open an email card in a draft workflow and select Sending. Send automatically releases the message to the worker. Queue for review pauses the participant at this email. In Delivery log, filter by Awaiting approval, open the email and review its scheduled content. Approve email queues it for sending. Skip email continues the workflow. Suppress email skips the step automatically and records the reason.

Additional required topic restricts just this email to subscribers of that topic. Leave it empty to use campaign consent alone. If the topic is missing, the participant skips the email and continues. Withdrawing global consent or the campaign topic ends the journey. Approval still requires the worker to check consent before sending.

To limit frequency, enter the maximum emails per profile and the rolling period in hours. For example, 2 in 24 hours skips this email if the profile already has two counted sends across campaigns during the preceding 24 hours. An authorized send counts while in progress, SMTP-accepted or unconfirmed. Zero disables the check on this step. Look in Delivery log for the reason a message was skipped and in Participants for the next step.

## Compare paths with a holdout

In Workflow designer, select Add experiment. Give the card a name and enter the profile event that signals success, such as a trial activation. Set the measurement window in days. On Paths, name the alternatives and assign positive whole percentages totaling 100. Mark exactly one row as Holdout. It leads directly to Finish. Connect every other row to the first step of its workflow path. For example, compare one setup email, a two-email workshop sequence and a group that receives neither.

After scheduling, open Path experiments on the campaign. The Profiles column counts each person once per experiment, starting when they first reach its card. The same person follows the same path on re-entry. Converted counts people with at least one matching event recorded during their window. A holdout participant can convert after reaching Finish. Pending counts people who can still convert. Refresh the campaign to see new events.

Conversion % is the share of assigned profiles that converted. The comparison column subtracts the holdout rate in percentage points. For example, 37.5% versus 25% gives +12.5 points. A dash means there is no comparison yet or the row is the baseline. Rates can change while observations are pending. To try a revised setup, duplicate the campaign and edit the new experiment.

## Choose the winning path

Open the scheduled campaign and select Path experiments. Compare the conversion rates and pending observations, then click Choose winner on the path you want to use. You can also choose the holdout to send new participants straight to Finish. Confirm the choice. The workflow designer marks the winning path.

Everyone who first reaches this experiment after confirmation follows the winner, including people who entered the campaign earlier and were waiting upstream. People who have already reached the experiment keep their original path on re-entry. Rollout counts the new profiles separately. The original groups continue to accrue conversions until their individual measurement windows end.

The decision is final for this experiment. To test a different allocation, duplicate the campaign and publish the copy.

## Set journey attributes

Choose Set Journey Attributes in the workflow designer. On Attributes, add a row for each key you want to set. Choose Fixed text to enter a value directly. To copy an existing value, select Profile attribute, Trigger event attribute or Journey attribute and enter the source key. The Conditions tab controls when the step runs.

For example, connect the matched path of a Wait Until invitation click to a card that sets `interest` to `workshop`. On the next Multi-Split, select Journey attribute and compare `interest` with `workshop`. Someone who clicks can receive workshop details, while the timeout path can lead to a reading guide.

Each enrollment keeps its own values. All rows read the values present on arrival at the card. A missing or null source leaves the destination as it was. Open Participants and select View path to inspect the assignments' outcome and the current journey attributes.

## Send a profile event

Add Send Event in the workflow designer and enter the event name. Leave Record on empty to use the current participant, or select an existing profile. In Event properties, add rows for fixed text and values from the participant, entry event or journey. A missing or null source omits that property. Choose JSON object to enter fixed structured values. An event can have empty properties.

Use Preview event to inspect the target and properties. Select a sample enrollment to resolve dynamic values. The preview only displays the event. Use Conditions to choose when the workflow records it.

For example, emit `workshop_requested` with an interest property, then use that name as the event trigger of a follow-up campaign. That campaign can check the triggering event's interest before sending its email. Events can also release a Wait Until step or count toward a path experiment goal. Participants → View path shows Event recorded or Skipped. The target profile’s Events tab contains the recorded event and its properties.

## Choose a winner automatically

On a draft Path experiment card, set Winner selection to Automatic, choose when enrollment closes and enter the minimum number of profiles required in every path. Manual is the default. The closing time applies to first arrival at this card. A profile that joined the campaign earlier but first reaches the card at or after closing is outside the comparison.

Odoo waits until the last sampled profile has had its full measurement window. Meanwhile new participants follow the published shares. Enable After close in the results table to see how many entered in this period. When the comparison is conclusive, new participants follow the winner. Earlier participants keep their assignments, including those who first arrived after closing. A winning holdout leads to Finish.

Open Path experiments and select Decision details to see the goal, minimum, cutoff and recorded counts. The leading path must beat every other path by more than the displayed margin. If any path falls short of its minimum or the comparison is inconclusive, the result is No winner determined. The published shares continue until a marketer optionally uses Choose winner. The automatic decision record remains available.

## Wait for several outcomes

In a draft workflow, add Wait Until, choose Ordered paths and set a timeout in minutes. Under Wait paths, add a named path, choose its destination and add at least one condition. Use the same rule groups as on a branch. Leave the destination empty to finish the journey. Choose the timeout destination separately.

Drag the paths into priority order. On each check the first matching path wins. For a workshop invitation, place Registered above Requested programme. Registration can then finish the journey even when the programme condition also matches. Connect the timeout to a reminder. Participants → View path shows the selected name or Timed out.

## Wait for a time from the triggering event

In an event-triggered campaign, open Wait Until → Ordered paths. Add a path, choose Trigger event time and enter the name of a top-level timestamp field, for example `starts_at`. Select At event time, Before or After. For Before and After enter a positive number of minutes. Choose the destination and place the path in priority order alongside cancellation or other conditions.

For example, set Before to 60 minutes to send a reminder an hour before the webinar. Include a time zone in each timestamp, such as `2026-12-07T18:00:00+02:00`. A target already reached on arrival is immediately eligible. A missing or invalid field leaves the other paths available. If no path qualifies by the timeout, the participant takes the timeout destination.

Tracking links and open pixels use the email service. Engagement appears in Odoo after the next export batch. During a backlog reports can lag behind the visit time. The recorded first and last times reflect the actual requests.

The Email preferences link opens on the public email service. Select or clear Receive email and choose topics, then save. A confirmation means the change is recorded. If the form reports a conflict, review the current choices and save again. When a large campaign is scheduled, the participant list fills in pages from the audience captured at publication.

## Wait for time spent on a step

In Wait Until, choose Ordered paths, add a path and select Elapsed time. Enter the minutes from arrival at this step, up to and including its timeout. For a reminder after one day, enter 1440. Place the invitation-click condition above the reminder to give a known click priority when both qualify on the same check. A restart preserves the original deadline.

## Update a manual segment

In the workflow designer choose Manual Segment Update. Select the manual segment and choose Add participant or Remove participant. Use the Conditions tab to limit the action. The next step can use the updated membership immediately. Participants → View path shows whether the participant was included, excluded or skipped. Changing membership preserves email consent and topic choices.

## Filter the event that starts a campaign

Choose Profile event in the campaign's Schedule section and enter the event name. Open Entry filter to add rules for top-level properties of that event. For example, enter plan, select Equals and enter pro. Leave the filter empty to accept every event with the configured name.

Use Contains for a case-sensitive substring, Exists for a value other than null and Negate to invert a rule. Give related rules the same group number and choose how to combine the groups under Match. The first qualifying event enrolls an eligible profile. Earlier events that fail the filter still appear in the profile history. Duplicate a scheduled campaign to edit its rules.

## Create or update a person in a workflow

Add Create or Update Person in the workflow designer. Choose Current participant, a fixed external ID or a top-level trigger event property containing the external ID. For an external ID, choose what happens if the profile is missing. To create it, provide a single email address or the event property containing it. The new profile uses the external ID as its initial name and starts with email consent off. The creation email applies only to new profiles.

On Profile attributes, add a row for each key. Enter fixed text or copy a value from the triggering event, the participant’s existing attributes or the journey. A missing or null source leaves the target key alone. Select Remove to delete a key. The Conditions tab controls whether the card runs. View path shows whether the profile was created, updated, unchanged or skipped because required data was unavailable.

To start a second campaign after an upgrade, create a dynamic segment. Set Profile attribute to plan and Equals text to pro, then select Enter segment in the second campaign. You can inspect the resulting attributes on the profile’s Attributes tab. Membership still requires email consent.

## Trace a campaign or a contact

Open Schedule on a campaign or Identity on a contact. Choose 30 min to trace the next half hour. The form shows the end time in your time zone and returns to Off at expiry. Press 30 min again to restart the half hour, Continuous to keep tracing, or Stop to end tracing for this record. Campaign tracing covers its participants, including after publication. Contact tracing follows that person across campaigns. Both start off. If both apply, tracing continues while either is active.

Use Participants → View path for the recorded business history. For a detailed investigation, give the administrator the record ID from the Odoo URL and the approximate time. The logs show the evaluated conditions, chosen route, next step, waits and delivery outcomes.

## People workspace

Overview combines identity, email preferences, trace controls, attributes, segments, recent activity and deliveries. In Attributes, use Edit attribute to set text, set a JSON value or remove a custom key. Recent attribute changes shows the old and new values for each changed key, including updates from workflows. Not set marks a missing key. Quoted text, an empty string, zero, false and JSON null retain their distinct meanings. Segments lets you edit manual memberships and inspect matching dynamic segments. Changed by shows the Odoo account for a direct edit. For Create or Update Person and Batch Update it shows the campaign and the numbered workflow step that changed this contact. Click the campaign name to open it.

Sent lists accepted, failed and unconfirmed deliveries. Filter by status and creation date or open the subject for delivery details. Activity combines events, changes to attributes and consent, workflow steps, delivery outcomes and engagement, with type and date filters. Click a linked entry for details. Journeys lists enrollments and their states. Use View path to inspect the participant’s decisions.

## Run Batch Update

Add Batch Update in the workflow designer and select the target segment. Each participant who reaches the card runs one batch over that segment. To update a segment once, send a single participant through the card. Choose Update profile attributes to set or remove keys, or Record an event to create a named event with optional properties on each target. Profile attribute sources read the target’s own values. Trigger and journey sources read the initiating participant’s data.

The worker fixes the target list when it starts processing the card. It skips deleted profiles and profiles that have since withdrawn email consent. The participant continues after the last page. View path shows affected and selected counts. An unchanged profile contributes only to the selected count.

## See who is waiting at a step

Open a scheduled campaign and select Workflow designer. Each step shows a waiting count. Click it to see the contacts currently at that step, then click a row to open the contact. Refresh counts updates the diagram. A contact with two journeys waiting at the same step appears once. Waiting journeys shows how many enrollments that row represents.

Next check shows the earliest scheduled check for that contact at a timer or condition. For Wait Until, Condition deadline shows the earliest timeout. A contact can leave earlier when a condition is met. An email awaiting approval, delivery or review and a batch in progress also keep their participant on the step.

When many contacts reach the same Wait Until deadline, the service can process up to 256 consecutive expired waits in one transaction. Each participant’s path shows the selected branch once its batch commits. An event received by the service at the deadline can still qualify even if Odoo records it later.

## See who took a branch

On a published diagram, each Branch and Multi-Split output shows how many distinct contacts have passed through it. Click Yes, No, a named path or All others to open its list, including when the count is zero. Each row opens the contact and shows the number of passages and the first and last passage times. Refresh counts updates the diagram.

A contact who takes the same output on two enrollments counts once on the diagram and has two passages in the list. A contact who takes different outputs appears on each of them. The count includes completed journeys.

On a Wait Until card, click Condition met, any named path or Timeout to see who left the wait through that output. The waiting badge shows contacts still at the step. Their passage is counted when the workflow records which output they took. If multiple ordered paths match, only the first matching path receives the passage.

On Random Cohort and Path experiment cards, click a path’s passed count to see the contacts who took it, including the holdout. Repeated entries on one path appear in the Passages column. If a cohort assigns the same contact to different paths on re-entry, the contact appears on each one. The winning path also counts new contacts who took it after winner selection. Open Path experiments for the original sample, conversion results and rollout figures.

The percentage beside each passed count uses all distinct contacts who took any output at that step as its denominator. Hover over the output to see the two counts. For example, 3 of 5 contacts gives 60%. Percentages may add up to more than 100% if a contact took different paths on re-entry. Before anyone takes a path, the diagram shows a dash. Once someone has passed, an unused output shows 0%. The percentage beside a cohort path name is its configured allocation.

## Workflow statistics

The published diagram shows the latest saved statistics and the time they were calculated. While you view it, the service refreshes the campaign about once a minute. Refresh counts reads the latest snapshot. Dashes appear while the first snapshot is being prepared. Click a count for the current contact list, which can include activity since the snapshot.

An Email card shows how many distinct contacts had a message accepted by SMTP at this step. Opened and Clicked show distinct contacts and their share of those accepted. Repeated sends, opens or clicks by one contact count once per metric. With no accepted contacts the rate is a dash. Tracking off means that the published step did not collect that metric.

Skipped, Failed and Unconfirmed appear on the Email card when at least one contact has that delivery outcome. Click a count to see the individual deliveries at this step, their contacts, outcome times and recorded reasons. A contact with two skipped deliveries counts once and has two rows in the list. An unconfirmed send may have reached the recipient. A step condition that bypasses the email creates no delivery.

## Start from a contact date

Choose Contact attribute date under Schedule. Enter a top-level profile attribute containing a date such as 2026-12-11. Select the time zone and choose On the date, Before the date or After the date. For a reminder on December 8, choose Before the date and enter 3 calendar days. Schedule the campaign and leave the sending service running.

Entry frequency defaults to Once per contact. For recurring renewals, choose Once per attribute date before scheduling. A contact with a December 11 renewal and then a January 11 renewal can enter once for each date. Changing the attribute back to December 11 does not repeat that reminder. Open Participants to see the triggering date for each enrollment.

## Start one journey per event

For a Profile event trigger, set Entry frequency to For each matching event before scheduling. Two paid orders with different event IDs can start two journeys for the same contact while both are active. Once per contact is the default. Participants shows the triggering event ID. Entry filters apply to each event.

Use a distinct event ID per business occurrence and reuse it when retrying the same payload. For example, put {{event.order_number}} in the email subject or visible message text. At send time it reads the top-level scalar order_number from that journey’s entry event. Absent or structured values render as empty text. The profile-only template preview has no entry event.

## Start a journey when a contact returns to a segment

For an Enter segment campaign, choose On every segment entry under Entry frequency before scheduling. Current members qualify at publication. If a member leaves and later returns, a new journey can start even while their previous journey is active. Keeping the same membership through repeated updates starts only one journey. Once per contact is the default.

Open Participants to see the entry number and time for each journey. For example, a customer may appear twice after qualifying for a manual or dynamic segment on two separate occasions. By default, leaving the segment lets an active journey continue. An entry without the required consent can leave a gap in the numbers.

To stop reminders once a contact leaves, turn on Exit on leaving segment before scheduling. For example, when a paid invoice takes a customer out of the overdue segment during a wait, that journey ends and its next email is skipped. Open Participants and click View path to see Ended at and Exit reason. A return starts a fresh journey only with On every segment entry.

In Participants, open View path to see the number and name of the step where a journey exited. On a published diagram, a step with recorded exits shows an Exited here count. Click it to see the contacts, how many journeys ended there for each and their most recent exit time. A contact who exits twice at the same step counts once on the card.

Click Exited here to see Contacts by exit reason above the contact list. All contacts counts each person once at that step. Each reason also counts a person once, even after several exits for that reason. A returning contact can appear under more than one reason, so the reason counts can add up to more than the total. The Exit reasons column shows all reasons recorded for each person at this step.

Select a reason above the exit contact list to open the journeys that ended for that reason at this step. The list shows the enrollment and exit times, newest exits first. Repeat exits by one contact appear on separate rows. For example, a segment departure count of two contacts may open three journeys if one contact left twice. Click View path on a row to inspect that particular journey.

For an Enter segment campaign with On every segment entry, set Minimum re-entry interval before scheduling. Enter 7 to require seven full days between qualifying entries for the same contact in that campaign. Zero is the default and allows every eligible return. If the contact first qualifies on Monday at 10:00 UTC, the following Monday at 10:00 UTC is the earliest qualifying return. An earlier return is skipped and keeps the original deadline. Staying in the segment past the deadline starts no journey. The contact must leave and enter again.

Open People, select the contact and choose Activity. Each Repeat entry skipped row shows when the contact returned, the campaign, its minimum interval in days, and the earliest time a fresh return can start a journey. Both times use your Odoo time zone. Click the campaign name to open it.

In the workflow designer, open Time Window and select Contact time zone. Set the Fallback time zone, opening and closing times, and start days. The window uses the contact’s timezone attribute, for example America/New_York. When this value is missing or invalid, the window uses the fallback. To use one schedule for everyone, keep Fixed time zone.

Open a Time Window card and choose Preview for a contact. Choose a contact and set the assumed arrival at the step in your Odoo time zone. Arrival defaults to now. The result shows the contact’s zone, the zone applied by the window, and whether the contact would pass immediately or wait. The passage appears in both the window’s local time with its UTC offset and your Odoo time. You can compare contacts or arrival dates before scheduling.

Under Signup forms, create a form, set its public title and introduction, and add text fields. For each field choose a label, the contact attribute key (for example company) and whether it is required. Publish the form and copy its public link. On the campaign select Confirmed signup form, choose the form and schedule. The audience is the people who confirm this form while the campaign is scheduled. A campaign topic still requires an existing subscription to that topic.

The visitor enters their email, completes the fields and agrees to receive email. They open the confirmation link in their mailbox, review the details and choose Confirm signup. Confirmation creates a contact or updates the single matching address, records email consent, merges filled attributes and then starts the eligible campaigns. An empty optional answer keeps its previous value. Each contact enters a given form-triggered campaign once.

Open Signup forms → Design to choose field background, text and border colors and button background and text colors. Select a swatch or type a six-digit hex color. The preview shows the current title, fields and button before saving. Enter a header or footer to use it on this form; leave either empty to inherit the service text. The same design follows visitors through email confirmation.

In Contact fields, enter a label, an Attribute key such as campaign_source, and utm_campaign in Hidden URL parameter. Keep Required off. Copy the Example tagged link and replace example with a campaign name. For instance, ?utm_campaign=spring stores spring in campaign_source after the visitor confirms their email. The visitor sees the same form for each campaign. A plain link preserves the previous value. Use the attribute in a segment or workflow condition. Anyone can edit a URL tag, so use it for attribution only.

For a confirmed signup campaign, choose Signup source at entry in a Branch condition or in the Multi-Split “Split by” field. Enter the mapped contact attribute key (for example campaign_source for the utm_campaign parameter). The rule uses the value supplied on this registration, even after the contact changes. A plain link supplies no tags. Open People → Journeys to see the form title and entry tags for each campaign. View path shows the signup link reconstructed from the recorded tags. Older journeys have no recorded signup source.

Open Signup forms → Source statistics on a form to compare its link sources. Submitted counts accepted registrations. Email confirmed counts registrations whose email confirmation completed. Entered a campaign counts those confirmations that created at least one new campaign journey. Two campaigns started by one confirmation count once. Links with the same mapped tags share a row, and links without tags appear under Untagged. A coalesced repeat submit, reopening the confirmation link or changing contact attributes later preserves the counts.

On Source statistics, the percentage beside Email confirmed is confirmations divided by submissions for that source. The percentage beside Entered a campaign is registrations that started at least one campaign divided by confirmations. For example, three submissions, two confirmations and one admission show 66.7% and 50%. A dash means the preceding stage has no registrations yet. A measured rate of zero appears as 0%.

## Copy part of a workflow

Open the source campaign’s Workflow designer, choose Copy steps, and click the title of each card to include. Click a title again to remove it. Choose Copy to draft, select another draft, and review the connections before confirming. The destination designer opens with the steps appended in their original order. Internal branches, named paths and references to selected emails point to their copies. An outgoing connection to an omitted step ends at Finish. If a rule refers to an omitted email, select a replacement before scheduling. Check how participants reach the first copied step, especially if the destination already has an explicit Finish.

## Branch or wait for an email outcome

In a Branch condition or a Wait Until path, select Specific email and choose an earlier email in this journey. Use Skipped when a delivery was recorded as skipped, for example when a contact lacked the email step’s topic. Failed means the service recorded a definite SMTP refusal. Unconfirmed means the service cannot tell whether the handoff succeeded. Missing deliveries do not match these statuses. The three outcomes work with opening and click tracking disabled. Use SMTP accepted for a successful handoff, or Opened and Clicked for tracked activity.

For example, route a skipped invitation to an alternative email and send the usual follow-up on the other branch. A Wait Until checks the same delivery and takes its timeout path if no condition matches by the deadline. Campaign consent and exit rules still apply.

## Query related Odoo records

In Workflow designer choose Query Objects. Select Profile events to look up this participant’s events, optionally by exact event name. Linked Odoo contact uses the partner on the profile. Sales orders uses that same partner and offers confirmed orders, quotations or all statuses when Sales is installed. A profile without a linked partner has no matching contact or orders.

On Query result choose one field from the first record or a list of up to 50 records with selected fields. Choose newest, oldest, or a repeatable sample from the latest 100 matches. Name the destination journey attribute. Preview for a contact shows the matching rows and the JSON that the step would save for that contact using your access. The Conditions tab controls whether the step runs.

For example, choose Sales orders, Confirmed orders, Newest first and Total amount. Save the single value as last_order_total. A following Branch can check whether this journey attribute exists. A query with no visible matches replaces any prior single value with null or a prior list with an empty list. Use single-value mode when branching on existence. A step skipped by its Conditions leaves the previous value alone. View path shows whether the query found records.

## Branching on an order amount

In Query Objects save the total of the first matching confirmed order to last_order_total. In Branch choose Journey attribute, enter last_order_total, select Greater than or equal to and enter 100. A total of 100 takes Yes. A total of 99.99 or a missing order takes No.

For several bands, choose the same journey attribute in Multi-Split. Use Between (inclusive) with Value 100 and Upper bound 150. Both endpoints take this path. Add Greater than 200 as a second path. An amount of 150.01 qualifies for neither and takes All others. When ranges overlap, the first matching row wins.

The numeric operators also include less than, less than or equal to, greater than and numeric equality. Numerically equal to treats 100 and 100.00 as equal. Use a dot or comma as the decimal separator and omit currency symbols and thousands separators. Compare amounts expressed in the same currency. An absent, boolean or nonnumeric value fails the numeric test. Negate inverts that result.

## Use journey attributes in email

In Query Objects save the total of the selected order to last_order_total. Place Email after the query. In Email templates enter a subject such as Order total: `{{journey.last_order_total}}` and use the same placeholder in the visible message text or in a shared design block. For an order of 125.75, both locations display 125.75.

Replace last_order_total with a top-level attribute key containing letters A–Z or a–z, digits, underscores or hyphens. The email uses the participant’s current enrollment, including changes made by preceding steps. Zero and false are displayed. A missing value, null, list or object inserts empty text.

Open Preview and choose a Preview profile, then a Sample journey. The list shows that contact’s enrollments by campaign, entry reference (when available) and journey number. Selecting a different enrollment immediately updates the subject, message text and shared blocks with its current attributes and triggering event. With the sample blank, journey and event placeholders stay visible. To check a captured copy, select a subscribed example.test profile and click Send to Mailpit. The test uses the values shown for the selected journey at the time of sending.

## Format an order total with its currency

In Query Objects select Sales orders, one field from the first record, and Total amount. Enter last_order_total as the journey attribute and enable Save order currency with the total. The step saves the numeric amount and its three-letter currency code from the same order. Branch and Multi-Split can still compare the numeric amount.

In the email subject, message text or a shared block, enter `{{journey.last_order_total|money}}`. An order of EUR 1234.5 appears as 1 234,50 € for a contact whose locale attribute is ru_RU. JPY 0 appears as 0 ¥. The default locale is en_US. Choose the enrollment in Preview to see the result.

For an earlier journey with a known currency, use a fixed code such as `{{journey.last_order_total|money:EUR}}`. This displays the amount in EUR without converting it. For event or API data, send the amount and its currency together, for example last_order_total and last_order_total_currency. An absent amount, missing currency or unrecognized currency code gives empty text.

## Send an itemized order confirmation

In Query Objects select Sales orders, one field from the first record and Total amount. Set the journey attribute to last_order_total and enable Save order items for email. The step saves the items, currency and numeric total together from the order selected by the query.

On the Message tab, place `{{journey.last_order_total_lines|order_lines}}` in its own paragraph. Use `{{journey.last_order_total|money}}` below it for the order total. If you choose a different journey attribute name, replace last_order_total in both placeholders. On Preview, select a profile and one of its journeys to see the receipt.

The table displays the sales line description, ordered quantity, unit price and line total after discounts and taxes, in order currency. Free items show zero. Sections, notes and down payments are omitted. The table respects the Sales report’s section settings for hidden items and prices. A journey with no saved items shows no table. Changes to a Sales order after the query leave the captured items intact.

## Match an order to its purchase event

For an event-triggered campaign, enter the event property name in Query Objects → Sales orders → Order number from event. For example, enter `order_number` for a purchase event carrying `{"order_number":"SO-A"}`. Keep Confirmed orders selected for order confirmations. Choose Total amount and Save order items for email to use that order’s total, currency and items in the message. Enable entry for each distinct matching event when the same contact should receive a receipt per purchase.

The lookup uses the original event of that journey. It requires one exact, case-sensitive order number belonging to the contact’s linked partner in the publishing company and selected order status. If the number is missing, unknown or ambiguous, the query returns an empty result. To send a receipt only for a match, add an Exists condition on the numeric total journey attribute to the Email step. Leave Order number from event empty to use the usual record order.

Open Preview for a contact and select the profile and a sample purchase event. Search by event name or external ID. Events with the same name show their external IDs. Select another purchase to see its matching order and the values the step would save.

## Route a receipt by the order lookup result

In a draft, open Query Objects and enable Branch on query result under Transitions. For Sales orders, connect Order found to Email and Order not found to Finish or to another step. You can also choose the destinations on the step form. A blank destination means Finish. Event and contact queries show Records found and No records found.

An order with a zero total takes Order found. A missing match, including an unknown or ambiguous event order number, takes Order not found. If step conditions skip a branching query, the journey finishes at that step. A query access error ends the journey with its access reason. Neither case counts as a lookup result. Existing linear queries keep their ordinary next step until branching is enabled in a draft.

After publication, each output shows its distinct contacts and its share of contacts that took a result path at this step. The service refreshes the summary once per minute while the graph is in use. Click either count to see the contacts and the number of passages per contact. A repeat buyer can appear on both outputs, so the two percentages can add up to more than 100%.

### Choose the send hour from a contact’s clicks

Open an automatic Email step, select **Sending → Use recommended send time** and set a fallback local hour from 0 to 23 (default 9). Choose **Preview send time** to try a contact and arrival time. The preview shows the local send time, time zone, number of clicked emails and whether the hour came from click history or the fallback.

After the contact clicks links in three distinct emails, their most frequent local click hour becomes the preferred hour. Each message contributes its first click. The calculation uses up to 32 recently clicked messages and breaks ties with the most recent first click. The contact’s timezone attribute sets the local clock, with UTC as the fallback.

A contact who arrives during the selected hour can receive the email immediately. Otherwise the email waits for that hour. When the contact comes directly from a Time Window, a closed window moves the delivery to its next opening. In Preview, select the incoming window for the path you want to test, or clear it for a path that bypasses the window. Open the delivery log to see the scheduled time and the evidence used when the contact reached the step.

## Route a contact by the link they clicked

In Branch → Conditions or on a Wait Until condition path, choose **Specific email**, an earlier Email step and **Clicked**. Under **Clicked link**, select a destination from the email or leave **Any tracked link**. The selector includes eligible links in shared blocks and both A/B templates. The full address matters, including query parameters. If a link is removed from the templates, choose a replacement before publishing.

Branch evaluates recorded clicks when the contact reaches it. Use Wait Until to give the contact time to respond. For example, give the guide and supplies links separate paths and connect the timeout to a reminder. A click belongs to the selected email in the current journey. If both paths match on the same evaluation, their displayed order sets priority.

## Look up recommendations in a collection

In **Collections**, create a catalog and add items with a name, category, description and URL. Drag the items into the order in which you want to recommend them. Add **Query Collection** to the workflow and choose the catalog. Use all items or filter by an exact category supplied as text, a contact attribute or a property of the original trigger event.

On **Collection result**, choose one field of the first matching item or a list of up to 50 items. Give the result an attribute key. **Preview collection** shows the matched rows and the values for a test contact. For an event-based category, choose a sample event from that contact. On execution the step saves the result on the contact and in the current journey. Later edits to the catalog affect future lookups.

For example, save a list under **accessories** and put `{{journey.accessories_names}}` in the email subject or body. Two matching items appear as “Travel tripod, Spare battery”. The structured list stays under the original key. An empty match clears a previous recommendation and the email placeholder renders empty.

### Route by the collection result

In a draft, open Query Collection → Transitions and enable **Branch on query result**. Connect **Items found** to a recommendation email and **Collection empty** to a fallback step or Finish. An unconnected output ends the journey. Finding a row qualifies even if the selected field is blank. The empty path means that the lookup returned zero matching items for that contact.

On the published diagram each output shows its distinct contacts and their percentage of all contacts who took a result path at this step. The service refreshes the summary once a minute while the diagram is in use. Click a count to see contacts and their passage counts. A repeat visitor counts once on each path they took.

### Measure conversion after an email

In the draft, open **Email → Tracking → Conversion goal**. Enter the exact event name, for example `purchase`, and choose how long a contact can convert. The default window is three days from SMTP acceptance. When several emails in the same campaign have that goal, the event counts for the most recently accepted email whose window includes the event. Opening or clicking the email is optional.

On the published diagram, **Converted** shows the number of distinct contacts who converted and their percentage among contacts whose email was accepted at this step. Click the count to see the contacts. The service refreshes the summary about once a minute while the diagram is in use.

In **Branch** or **Wait Until**, select **Specific email**, choose an earlier Email step with a goal and select **Converted**. Branch checks when the contact reaches it. Wait Until can wait up to its own deadline. Set that deadline to cover the part of the email’s conversion window you want to observe. Both rules follow the selected email in the current journey.

## Send a one-time email

Open Broadcasts and choose New. Name the broadcast and select or create an email template. Select a contact to preview the subject and body. Send test to Mailpit accepts a subscribed test contact with an address at example.test.

In Recipients, select a segment and optionally a subscription topic and rolling email limit. In Schedule, choose immediate delivery or a future time in your Odoo time zone. In Goal, optionally enter an event and the number of days after SMTP acceptance in which it counts as a conversion.

Open Review broadcast to see the estimated audience and settings. Confirm send freezes the email. At the scheduled time the service selects the subscribed members of the segment and topic. A later opt-out is checked before delivery. Results shows the selected audience, pending and final outcomes, opens, clicks and conversions. The service refreshes the counts about once a minute. Open Recipients for each contact’s outcome or Delivery log for individual emails. Duplicate a broadcast to prepare another send.

Choose Pause sending on a scheduled or sending broadcast. Before audience selection, resuming uses the original schedule and selects current subscribers when due. After selection, Resume sending continues with the remaining recipients in the captured audience. Emails already authorized for SMTP may finish during the pause.

In a draft, open **Recipients → Select from CSV**. Upload a UTF-8 file with one identifier column named `email` or `external_id` (`id` also means external ID). Email matching ignores case. External IDs are case-sensitive. Choose **Preview matches** to see names and row outcomes for the first 100 rows and totals for the whole file. An email shared by several profiles is ambiguous. Unknown values, ambiguous matches and repeated rows add no recipients.

**Use matched contacts** creates a manual segment from the matches and selects it for this draft. Cancel keeps the previous audience. The subscribed count reflects the selected topic at preview time. The service checks consent again for the actual send.

To send at the same local time on a particular date, open **Schedule** and choose **Schedule in each recipient’s time zone**. Enter the local date and time (24-hour clock) and select a fallback zone. For example, 09:00 reaches a subscriber in Tokyo before one in New York. The service uses the contact’s `timezone` attribute or the fallback (UTC by default) if the value is missing or invalid.

Selection opens when UTC+14 reaches that time. The service then saves the audience and each recipient’s send time. If you confirm later that day, contacts whose time has passed are eligible immediately. A spring clock gap shifts the send forward by the gap. A repeated autumn time uses its second occurrence. Pausing and resuming keeps the saved times.

In **Schedule → Sending limit**, set **Emails per minute** to the maximum number of emails this broadcast may start sending in any 60 seconds. The default is 0 for unlimited sending. Workers share the limit. Once it is reached, remaining recipients wait and are checked again before sending. Pause and resume preserve the current allowance. Other broadcasts use their own settings.

Open **Results → Most-clicked links** to see up to 20 destinations from this broadcast. **Unique recipients** counts a contact once per destination. **Total clicks** includes repeat visits. Links are ordered by unique recipients, then by total clicks. Repeated placements of the same URL share one row. URLs with different query parameters have separate rows. The table uses the same service statistics update shown in Results.

In **Content → Email preview**, each tracked link shows its unique recipients and total clicks after the first link statistics update. A link with no clicks shows two zeros. If a button and a text link point to the same URL, both display the same totals. The preview includes links below the top 20 and uses the same snapshot as Results. The badges appear only in the Odoo preview.

In **Delivery log**, read **SMTP code** and **SMTP refusal reason** for the selected email. A 4xx reply indicates a temporary refusal and a 5xx reply a permanent refusal of this SMTP operation. The server text can identify the sender, recipient or message issue. Open the row to read the full recorded reason. These columns are empty for accepted sends, deliveries without a reply, and historical outcomes without recorded SMTP diagnostics.

When three different emails to the same recipient domain receive temporary SMTP refusals (4xx) within one minute, new sends to that domain wait at least ten seconds between authorizations. The rule applies across campaigns and broadcasts. Normal speed returns five minutes after the last temporary refusal. Pending emails retain their place in the delivery process.

After a definite temporary SMTP refusal, the same email returns to Pending. In **Delivery log**, open the email to see **Scheduled retries**, the latest refusal and the earliest next send time in **Due**. The first retry waits one minute, the second five minutes and the third fifteen minutes, each measured from the preceding refusal. If the fourth attempt also fails, the email is marked Failed. A permanent refusal ends sending immediately. An unconfirmed send requires review. The workflow waits for the outcome while a retry is pending.

In **Email service → Service queues → SMTP retries**, **Waiting to retry** is the number of emails currently queued for another attempt after a temporary refusal. It includes emails held by a paused broadcast or a sending limit. **Retries exhausted (all time)** counts deliveries whose final attempt also received a temporary refusal. An email that later succeeds leaves the waiting count. Each delivery counts once.

Click either number under **SMTP retries** to open the corresponding emails in Delivery log. Select a row to inspect the recipient, next due time and SMTP reply. The list uses current delivery states, so it can change before the next minute’s count. A zero also opens the list.

Open an email in **Delivery log → Send attempts**. Each row represents one authorized attempt in chronological order. Started records the handoff to the service, and Finished records when Odoo received the result or marked it unconfirmed. Compare the SMTP code and reason across attempts. After a successful retry, earlier refusals remain visible. A confirmed SMTP acceptance from the current service shows 250. A missing server reply leaves the code blank.

In a draft broadcast, open **Schedule → Daily volume (UTC)** and enable **Gradually increase daily volume**. Enter the starting and target daily limits, the number of growth days and the 4xx threshold. For example, 500 to 2,000 over four days gives 500 → 1,000 → 1,500 → 2,000. The preview assumes healthy sending days. After sending starts, the schedule shows the active UTC day, daily limit, new emails authorized and the reason for the last decision. A hold keeps sending at the previous limit. Growth resumes after a healthy day.

Open **Schedule → Daily limit history** in a broadcast with a daily ramp. The newest sending day appears first. Each closed day shows its UTC date, limit, number of distinct emails attempted, number that received a temporary SMTP refusal, refusal percentage and the growth decision. The next limit shows what the following sending day received. When the broadcast finishes, the last row shows its final results. The active day shows its limit while results are pending.

### Follow up on a previous broadcast

In **Recipients**, choose a previous broadcast whose audience has been selected. Choose SMTP acceptance, an open, a click or no click. For either click condition you can select a link from the published email or use any tracked link. To remind subscribers who missed a registration link, select **Did not click** and the registration URL. People who clicked another link still qualify. Only accepted emails with tracking for the selected link qualify for this reminder.

You can narrow the results with a segment, CSV or subscription topic. Check the estimated count in Recipients or Review. Selection runs again when sending starts, so new clicks and unsubscribes can change the final count.

### Measure a purchase after a click

In **Goal**, enter the event name, choose SMTP acceptance, first open or first click on any tracked link, and set the window in days. For a specific product, add a property such as **sku** with the expected value **ABC**. All listed properties must match. Leave the list empty to accept any event with that name in the window. Later clicks or opens do not restart the window. Each email counts at most once in **Results**.

### Read daily send volume

In **Schedule**, compare the bars for distinct emails authorized, accepted by SMTP and refused with a 4xx per UTC day. A successful retry after a temporary refusal appears in both outcome columns. With gradual growth, **New / limit** shows how many new emails used the daily allowance. A retry on a later day counts in that day’s authorized volume without using another place.

### Choose a broadcast winner automatically

On **Content**, select the first template (A), enable **A/B test** and choose a different template B. Preview both messages for a contact and send test copies to Mailpit. Keep tracking on. For a click test, include a tracked link in each variant. For a conversion test, configure **Goal** first.

Open **A/B test**. Choose the percentage to test, the winning metric and the observation time in minutes. The defaults are 20%, click rate and 60 minutes. Check the estimated group sizes in Review. For 100 recipients at 20%, ten receive A, ten receive B and 80 wait. The service randomly assigns two equal groups when it captures the audience. Each group rounds down to a whole person with a minimum of one. With fewer than three recipients, everyone gets A immediately.

The observation timer starts when the service summary confirms all test outcomes, including retries. Interactions since sending count through the deadline. The winner has the higher share of SMTP-accepted test emails with at least one open, click or qualifying conversion. Ties go to A. If only one variant has accepted mail, it wins. If neither does, A is used. **A/B test** shows the deadline, scores, winner and reason. The scores freeze at selection. **Results** includes the entire broadcast.

### Require a significant difference

To use a fallback when a higher rate could be due to chance, enable **Require statistical significance** on the **A/B test** tab. Select A or B as the fallback. The option starts off, so the usual higher-rate and tie rules apply until you enable it.

Set **One extension (minutes)** to zero for a single decision. A result with p ≤ 0.05 selects the higher rate. Otherwise the remaining audience receives the fallback. Enter a positive duration to allow one extra observation period with the same sample. Each of the two planned checks then uses p ≤ 0.025. If the first result is inconclusive, recipients wait through the extension. If the second result is also inconclusive, the fallback is sent.

The tab shows the p-value for each completed check, the current deadline, the selected variant and the reason. With fewer than three recipients or no SMTP acceptances in either group, the service uses the fallback directly.

## Data Index and smart segments

Open **Data Index** to find profile attributes, events and event properties. Filter by type or search for a key or event name. Each row shows the observed JSON types, a masked example, total occurrences, distinct contacts and the last observation. Event rows also show the last 24 hours. An attribute counts once per current profile. Its last observation uses the latest update to a profile carrying that key. Open a row to see segments and campaign triggers or goals that use it. **Create segment** starts a draft with that key already selected.

1. In **Segments**, choose **Dynamic**. Any filters above **Smart rules** still apply.
2. Select **All rules (AND)** or **Any rule (OR)**. Use **Add rule** to add a condition and **Add group** to nest another set. **Negate** reverses a condition or group.
3. Choose a profile key, an event, email activity or another segment. Key suggestions come from the index. You can also type a key. For events, choose a count or **Never** and optionally filter a property on the same event. For click rules, enter the exact tracked URL to restrict the match to one link. Enter a rolling number of days or use zero for all time.
4. Save and use **Preview audience** for current subscribers. **Explain membership** checks a contact against each rule and shows consent separately. A contact can belong to a segment without qualifying for email.
5. Check **Size history** for changes in totals and **Membership history** for each observed stay. The service records its observation time. Brief changes between checks can be missed.

For example, combine a plan of `pro` with at least two `purchase` events in 30 days where `amount` is at least 50. Add a **Never** rule for `refund` in the same period. Only purchases meeting the amount threshold count.

## Design Studio and message languages

1. Open **Email templates**, enter the subject and write the core email on **Message**. Use **Design Studio** to choose a brand and add text, images, buttons, two columns, dividers, products, order tables, logos, signatures or recommendations. Saving a new component also adds it to **Design blocks** for reuse.
2. Select **Reuse a design block** to insert a saved component. Drag rows to set their order within each placement. Open a row to place it before or after the message. Changing a shared block updates drafts that use it. Scheduled campaigns retain their published content.
3. For conditional content, open the row and change **Show to** from **Everyone** to a contact attribute, trigger event property or journey attribute. Choose the key and comparison. **Reverse match** inverts the result. A missing value fails a positive match. **Otherwise show** can substitute another block. Leave it empty to hide the original on a mismatch.
4. In **Languages**, set the default code and the contact attribute that holds the language, initially `locale`. Add one row per additional language. For `pl_PL`, the system tries `pl-pl`, then `pl`, then the default. A blank subject or body uses its default independently. On a shared block, use **Language replacements** to choose the component for a translated version. Missing replacements keep the original block.
5. Choose a preview profile and switch between **Desktop** and **Mobile**. On **Preview**, optionally select a journey belonging to that person. **Preview language** overrides the contact for preview and the Mailpit test only. Clear it to verify automatic selection. After sending, **Languages** shows accepted emails and unique opened and clicked emails by language. Open **Deliveries by language** for individual records.

Use `{{profile.city}}` for a contact attribute and `{{data.reference}}` for request data, equivalent to `{{journey.reference}}`. For an order table, enter a journey list key such as `last_order_total_lines`. For recommendations, select the contact, event or journey list. The first 12 entries can display a `product` name and optional `price`. Check the preview with both populated and missing values.

## Transactional emails

Open OduCustomer → Email → Transactional emails and create a message. Choose an email template and give it a unique, case-sensitive key such as `order.confirmed`. Add a required subscription topic if needed. Use `{{data.order}}` in the subject or body to show the order number supplied by the calling application. API requests shows a sample using your key.

Choose Publish to freeze the message, including its language variants and design blocks. Each request targets one subscribed profile. Transactional emails take priority over marketing messages and do not count toward global marketing limits. Check API requests for enrollment and Delivery log for the sending outcome. An enrollment count of zero means the profile did not qualify.

Pause stops new requests. Messages already enrolled can still be sent. Resume uses the same published content. To revise a message, publish a new key and update the calling application.

## Marketing priority and waiting

Choose **Send Priority** before scheduling a campaign or on the **Recipients** tab of a broadcast. Transactional requests go first, then high, normal and low priority marketing emails. Priority applies to work ready for selection. It cannot interrupt messages already handed to the service.

In **Delivery log**, filter by **Waiting for a marketing slot**. Open an email to compare **Due** with the **Frequency wait deadline**. If the limit leaves no time before the deadline, the email is skipped and the journey continues. No SMTP attempt is recorded for waiting or skipping. The **Size history** chart in Segments compares subscribers with the rest of the membership on the current page, oldest first.

## Prepare and check an email

Open **Library → Email templates**. The Library also holds snippets, design blocks, brand styles and collections. Use **Email** for recurring newsletters, transactional messages and the delivery log. **Forms and data** groups signup forms, topics and Data Index.

1. Choose **Library → Snippets** to save a short text with a unique key. Copy a token such as `{{snippet.support_hours}}` into the subject, inbox preview or body. Keep snippets to plain text. Editing a snippet changes drafts and future publications. Published copies retain their original wording.
2. Fill in the inbox preview below the subject. Each translation can have its own preview. In **Sending**, set a sender name, From and Reply-To and request a plain-text alternative if needed. Addresses must belong to `example.test` or its subdomains.
3. In **Links**, optionally enable UTM parameters and name the campaign. Check **Final destinations**. Parameters already in the link win. UTM tags work with click tracking on or off. Put signed or private links in **Direct links**, one exact original address per line. Those links bypass both rewriting and click tracking. Use the original URL in conditions and reports.
4. Open **Review**, enter expected languages such as `en, pl, ru` and choose a profile or journey in Preview. Review checks each language and both outcomes of conditional content. Fix errors before publishing. Warnings flag missing translations or sample data, long messages and missing image descriptions. It checks address syntax without opening the links. Send a test to a subscribed test profile and inspect the result in Mailpit.

## Control a published campaign

Use **Pause** to hold new entries and queued work. Wait deadlines keep running. A send already authorized for SMTP may finish. **Resume** makes overdue work eligible again. Events that occur during the pause do not replay as new entries. Leaving a segment can still end a journey.

Set a scheduled stop on a draft or choose **Stop campaign** after publication. **Finish current journeys** closes admissions and allows existing participants to continue, including when paused. Review any messages awaiting approval. **Exit immediately** also cancels pending work in batches. Cancel a scheduled stop before the deadline or interrupt a campaign that is finishing.

Open **Status history** to see who changed the schedule or state. Archive a stopped campaign to remove it from the default list. Restoring it keeps it stopped. **New revision** opens a separate draft with the workflow connections and current template references. Review and schedule it separately. The original campaign and its participants stay in place.

## Import and export people

1. In **People**, choose **Import CSV**. Upload a UTF-8 file with a header. Choose whether to create profiles, update existing ones or do both. Optionally add matching profiles to a manual segment. Changes to subscribed profiles can trigger active campaigns.
2. Select **Match columns**. Map the profile’s business identifier to **External ID**. This wizard uses `external_id` as the match key. New profiles also need `name` and `email`. Use `attribute.city` for text or `json.points` for a number. You can also map custom headings or ignore columns. Empty cells keep existing values.
3. Choose **Preview import**. Check totals and download **Row errors** if needed. Repeated identifiers, repeated email addresses, conflicts with another profile and attempts to change an existing address are rejected. **Edit mapping** lets you revise and preview again. Choose **Import profiles** or confirm **Import valid rows** to skip rejected rows.
4. For an export, select people and choose **Export CSV**, or choose a segment or all profiles in the wizard. Optionally exclude a segment, limit the file to subscribers and enter comma-separated attribute keys. Click **Prepare CSV** and download the file.

New profiles start unsubscribed. Imports leave existing consent, topics and email addresses unchanged. A subscription column in an exported file is for reference only.

## Review profiles updated by an integration

In **People**, find the person by external ID and open **Attributes**. **Recent attribute changes** shows which values the integration changed. An update to `plan` leaves other attributes in place. A new profile starts without email consent. Existing email addresses, consent and topic choices stay unchanged. If an expected change is missing, give the administrator the request ID so they can check its receipt.

## Start a journey from an Odoo record

1. Choose **Odoo record or relationship** in a campaign. Select a model, segment and related contact. Only subscribed profiles in the segment linked to that Odoo contact can enter. A required topic also applies.
2. Choose creation, update, relationship addition or removal, or a record date. For updates, leave the watched field empty for any listed property or choose a field and optional previous and new values. For example, watch sales order `state` changing to `sale` for confirmation or `cancel` for cancellation. For a paid customer invoice, watch `payment_state` changing to `paid`. A contact relationship tracks its parent company. Removing a relationship uses the former contact.
3. For a date, choose the field, time zone and how many calendar days before or after it to start. Choose whether a contact enters once, once per record or for each matching change or date. Enable **Exit when the record stops matching** to end a waiting journey if the watched value changes again or the entry rules stop matching.
4. In **Entry filter**, use a listed property such as `amount_total` or test an earlier value with `previous_state`. **Preview record trigger** in the campaign or designer samples current values without starting a journey. It cannot reconstruct previous values. Check the source ID and saved data in the participant path.
5. In **Additional shared fields**, enter the names that may be shared with the marketing team, such as `amount_total`. The ID, name and watched field or relationship are included automatically. On reassignment use a relationship trigger. The incoming contact receives no previous values from the former contact. Use `{{journey.object_name}}` for the order number and `{{journey.object_amount_total|money}}` for the saved total. Branch on a journey attribute such as `object_previous_state`. To fetch the current items from that same order, add **Query Objects**, choose sales orders and enable **Use the order that started this journey**. Select the total and include the items. Preview with the contact and order ID.

## Measure conversions and revenue

1. Open **Goals** in a campaign or **Goal** in a broadcast. Choose a conversion event such as `order.paid`, the window in days and when it starts. Open and click windows require tracking. Optional event properties narrow the goal to matching purchases. A campaign goal covers all email steps and leaves step goals and exit rules unchanged.
2. Enter a contact target, an amount property such as `amount`, or both. For revenue, choose the currency property, usually `currency`, the goal currency and an optional target. For example, with `USD` selected, an event containing `{"amount": 125.50, "currency": "USD"}` adds 125.50. Missing or invalid amounts and other currencies count as conversions with no revenue.
3. After sending, open **Goals** or the broadcast’s **Results**. The report counts distinct converted contacts among contacts with an accepted email. Every matching event contributes once per campaign, to the latest eligible email and its variant. A returning buyer can appear in several rows. Use the campaign total for distinct contacts.
4. Choose **View attributed events** to see the credited step, variant and amount. Filter by revenue status to investigate exclusions. Open the recorded event to check its data or select **View contact** for the profile.

## Recurring newsletters

Open **Recurring newsletters** and select a template, segment and optional subscription topic. Choose a daily, weekly or monthly interval, a start date and an optional inclusive end date. For a fortnightly newsletter choose Weekly, enter `2` and select the weekdays. Weeks begin on Monday. Short months use their last day when needed.

Enter the local send time and time zone. Review the upcoming dates and delivery limits, then choose **Start newsletter**. Each issue uses the current template and selects eligible subscribers when its broadcast starts. **Issue history** opens each broadcast and shows skipped dates or publication problems.

Pause before editing. Resuming starts with the next future date. Ending a schedule is permanent. Existing broadcasts continue independently. To stop an existing issue, pause that broadcast separately.

## Attach an Odoo report to a transactional email

1. Link the recipient’s profile to the Odoo contact on the document. Their email addresses must match.
2. On a draft **Transactional email**, open **PDF attachment**. Choose **Contact details**, a quotation or sales order, or a posted customer invoice or credit note. Leave the report blank for an email without a PDF.
3. Keep the default key `report_id` or enter the top-level key your application sends in `data`. Check the example on **API requests** and publish. Supply the numeric Odoo record ID for each message. For contact details, use the linked contact’s ID.
4. Open **Delivery log** to see the attachment status, filename, size and any rendering failures. A required PDF must be ready before the email can be sent. **PDF attached** means the mail server accepted the message with the file.

## Signup forms and email preferences in several languages

In **Signup forms**, save the form and use the language button on each field to translate the title, introduction, visible field labels, header and footer. Translate topic names in **Subscription topics**. Open **Design**, choose **Preview language** and check the saved wording. For a published form, **Copy language link** gives you a link such as `?lang=pl`. Add tracking tags with `&utm_source=summer` if you mapped that parameter.

A link can select the language. Otherwise preferences use the contact’s `locale` when available, followed by browser languages and English. Anonymous signup starts with the browser language. Switching languages keeps typed answers and checkbox choices. It sends no email and saves no consent.

The confirmation email, review and result use the language chosen at signup. The email also identifies this language in its `Content-Language` header. Confirming fills a missing contact locale. An existing locale stays in place unless a mapped field explicitly supplies a new value. The preferences page saves changes only when the recipient chooses **Save preferences**. In **People**, public consent changes show the language used for that decision.

## Unsubscribe from a marketing email

A mail app may offer an unsubscribe action above a marketing message. Using it turns off email for the contact and preserves the selected topics. Use **Email preferences** inside the message to review topics or subscribe again. A repeated request from an older message cannot undo newer consent choices. Transactional messages and signup confirmations omit the one-click action.

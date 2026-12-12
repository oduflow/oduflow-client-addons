# OduCustomer use cases

Choose a task. Each example gives you sample data, steps to follow in Odoo and a way to check the outcome. The examples use the English interface labels.

| Task | Where to look |
| --- | --- |
| Import contacts, inspect a profile and explain audience selection | [People](#people) |
| Collect subscriptions and compare sources | [Signup forms](#signup-forms) |
| Decide when to enroll, re-enroll or stop a campaign | [Campaigns](#campaigns) |
| Check a route, wait for a response or change data | [Workflow](#workflow) |
| Find an order, check its total and recommend products | [Query Objects](#query-objects) |
| Design, translate and control an email | [Email](#email) |
| Measure impact and choose a winner | [Experiments](#experiments) |
| Send an announcement, follow up on registration or publish a digest | [Broadcasts](#broadcasts) |
| Connect an application and attach an invoice | [API](#api) |
| Read diagram counts and attribute revenue to an email | [Reports](#reports) |
| Locate a delay, investigate SMTP refusals or trace a contact | [Email service](#email-service) |

To check a route without sending email, start with case 12. To test the actual email, use a separate test database, synthetic addresses such as `alex@example.test` and SMTP routed exclusively to Mailpit. **Send to Mailpit** creates a test campaign and a delivery record. **SMTP accepted** means the mail server accepted the message.

## People

### 1. Update customer records from a CRM export

In **People → Import CSV**, upload a UTF-8 file with `external_id`, `name`, `email`, `attribute.city` and `json.points` columns. Give customer `C-42` the city Warsaw and 150 points. For a second import, keep the same ID and change the points to 180. Check the update count in **Preview import**. Review duplicates and attempts to change an address in **Row errors**. Choose **Import profiles**.

You should see one customer with 180 points. A blank cell preserves the previous value. Obtain email consent separately for new customers. A consent column in the file cannot grant it.

### 2. Find out why a contact stopped receiving emails

Open **People → Overview** and check the address, consent and topics. In **Attributes → Recent attribute changes**, compare the old and new values of `plan`. **Changed by** shows the user or the campaign and step number. The history distinguishes `false`, `0` and a missing key.

Compare **Segments** with the audience rules. Find the event or consent withdrawal in **Activity**, inspect the decision in **Journeys → View path** and open the delivery outcome in **Sent**. This tells you whether a plan change prevented entry or a step skipped the email during a journey.

### 3. Find repeat buyers without refunds

In **Forms and data → Data Index**, check that the `purchase` event reports `amount` as a number. In a dynamic segment, combine three requirements with AND. The `plan` must equal `pro`, at least two purchases in the last 30 days must each have an `amount` of 50 or more, and there must be no `refund` events.

Purchases of 45 and 70 produce just one match. Check the contact with **Explain membership**, then use **Preview audience** to account for subscriptions. To compare with the CRM, use **Export CSV** and restrict it to this segment and the attributes you need.

## Signup forms

### 4. Collect webinar registrations in two languages

In **Email service → Public form layout**, upload the common logo and set the header and footer text. In **Forms and data → Signup forms**, add a required Company field with **Attribute key** `company`. In **Design**, choose text, border, field background and button colors. Leave the local header and footer empty to inherit the common layout.

Translate the title and field labels, check **Preview language** and publish the form. Use **Copy language link** for Polish. Switching languages preserves typed answers. The confirmation email uses the selected language.

### 5. Send a welcome email after address confirmation

In **Campaigns**, choose **Confirmed signup form**, select the published form and schedule the campaign before registration. Complete the form and give consent. In Mailpit, follow the link in the first email and review the registration details. Look for the journey and welcome email only after choosing **Confirm signup**.

Confirmation creates a profile or updates the single matching address. Each contact can enter this campaign once. A campaign topic requires an existing subscription to that topic.

### 6. Compare ads and partner referrals on a single form

In **Contact fields**, add an optional `campaign_source` key and set **Hidden URL parameter** to `utm_campaign`. Use links with `?lang=pl&utm_campaign=spring` and `?lang=pl&utm_campaign=partner`. In **Branch** or **Multi-Split**, choose **Signup source at entry** and the same key. Provide a path for untagged links.

**Journeys** preserves the entry tag after the profile changes. An untagged link does not inherit a previous source from the profile. Visitors can edit URL tags, so never use them to grant access.

### 7. Find where registrations drop off

Open **Signup forms → Source statistics**. Suppose a partner brought in three accepted registrations, two confirmations and one confirmation that started a campaign. **Email confirmed** shows 66.7% of submissions. **Entered a campaign** shows 50% of confirmations. Two campaigns started by one confirmation count as one successful admission here.

If the first rate is low, check confirmation email delivery. For the second, check publication time, topic and prior entries. A dash means the preceding stage has no records yet.

### 8. Keep product news and opt out of promotions

Create two topics in **Subscription topics**. Follow **Email preferences** in a message, keep product news, clear promotions and choose **Save preferences**. In **People → Activity**, check the topics and the language used for that decision.

The mail app’s one-click unsubscribe disables general email consent and preserves topic choices. An old unsubscribe request cannot reverse a later resubscription. Signup confirmations and transactional messages omit this action.

## Campaigns

### 9. Offer renewal three days before a contract expires

Store the expiry date in `renewal_date`. Choose **Contact attribute date**, enter the key, set **Before the date** to three calendar days and select **Once per attribute date**. For a May 20 expiry, expect entry on May 17. Enter a new date after renewal.

Check the dates in **Participants**. Changing an unrelated attribute while keeping the expiry date does not create another journey for the same date.

### 10. Remind returning segment members at least a week apart

For customers with unfinished purchases, choose **Enter segment → On every segment entry**. Set **Minimum re-entry interval** to seven days and enable **Exit on leaving segment**. Current members already qualify at publication.

A purchase should remove the customer from the segment and end reminders. Returning two days after entry appears as a skipped entry in **Activity**. Remaining in the segment until the week ends is insufficient. The customer needs to leave and return again.

### 11. Reuse a sequence and replace a live campaign

In **Workflow designer → Copy steps**, select the steps and copy them into a draft. Connect the first copied step to the rest of the diagram. Check outputs leading to omitted steps and rules referencing an email you left behind. Connections within the selection survive the copy.

For a full copy use **New revision**. Publish the new draft separately. Coordinate the original campaign’s stop with the new launch to avoid enrolling the audience twice. **Finish current journeys** lets existing participants finish. **Exit immediately** ends journeys, though an authorized send may still go through.

## Workflow

### 12. Test the diagram without sending email

In a saved draft, connect a **Branch** to two different emails. Check whether the numeric profile attribute `points` is at least 100. Put a rewards email on **Yes** and a welcome email on **No**. After rewards, add a **Wait Until** for the `purchase` event. Connect the matching path to a thank-you email and the 120-minute timeout to a reminder.

Open **Workflow designer → Simulate** and choose a contact who has consented and has no purchases. In **Contact attributes**, enter `{"points":99}`. Choose **Run simulation**. The welcome email should be the only message on the path. Choose **Edit scenario**, change the value to `{"points":100}` and run again. Expect rewards, then a reminder two hours later.

Now add `purchase` at minute 30 under **Simulated events**. Use **Play** to follow the highlighted path to the thank-you email. Check the wait times and open **Plain text preview**. The saved balance, delivery log and branch counts stay unchanged.

### 13. Respond to interest in a specific link

Include links to the program and registration in an invitation. Set **Wait Until → Ordered paths** to wait for two days. On the first path, select **Specific email → Clicked** and choose the registration URL in **Clicked link**. Use the program on the second path and **Elapsed time** of 1440 minutes on the third. Connect a reminder to the third path and configure **Timeout**.

If both clicks are known at the same check, the first row wins. The full URL, including its parameters, matters. A **Branch** with the same rule checks recorded clicks on arrival without waiting for a response.

### 14. Remind attendees an hour before a webinar unless canceled

Start the campaign on `registered`. Include `starts_at` with the value `2027-05-10T18:00:00+02:00`. In **Wait Until**, put the cancellation condition first, then set **Trigger event time → Before** to 60 minutes. Allow enough time for the reminder before the timeout and end the timeout path without sending.

Expect the second path to qualify at 17:00 in the given time zone. A late arrival qualifies immediately. An invalid timestamp leaves cancellation and timeout available.

### 15. Respect working hours in another country

In **Time Window → Contact time zone**, set Monday through Friday, 09:00 to 18:00, with `Europe/Warsaw` as the fallback. In **Preview for a contact**, enter the arrival in your own time zone. If it is already past 18:00 on Friday for the customer, the step waits until Monday at 09:00 local time. Compare with a profile missing `timezone`.

For an overnight shift, choose Friday from 22:00 to 02:00. Saturday at 01:30 belongs to the Friday window.

### 16. Choose the send hour from clicks

In **Email → Sending**, enable **Use recommended send time** and set the fallback hour to 9. A customer’s first clicks in three different emails occurred at 11:10, 11:45 and 16:00 local time. **Preview send time** should show hour 11. Repeated clicks in the same email carry no extra weight.

Fewer than three clicked messages means the fallback hour applies. An unknown time zone defaults to UTC. If a **Time Window** directly precedes the email, check whether delivery moves to the next opening.

### 17. Pass a customer’s interest to a second campaign

In **Set Journey Attributes**, set `interest` to `workshop` for this journey. Use **Create or Update Person** to copy it to the profile for future campaigns. Add the contact to the invitation list through **Manual Segment Update**. Then use **Send Event** to create `workshop_requested` with that interest.

Start the second campaign on **Profile event**. In **Entry filter**, require `interest` to equal `workshop`. Check the event in **Activity** and both paths in **Journeys**. Manual segment membership preserves existing consent.

### 18. Update profiles in bulk when a promotion ends

Route one participant through **Batch Update → Update profile attributes**. Choose the target segment and remove `promo_code`. For a separate task, **Record an event** can add an event to each target. Compare selected and changed profile counts with attribute history.

Each participant reaching the step starts another batch across the whole segment. A **Profile attribute** source reads each target’s own data. Event and journey sources use data from the participant who initiated the batch.

## Query Objects

### 19. Send the correct confirmation for each of two orders

With Sales installed, prepare two confirmed orders `SO-A` and `SO-B` for the same customer. Link the profile to that Odoo contact. In the campaign, choose **Profile event** with the name `purchase` and **For each matching event**. Submit two distinct event IDs, each with its own `order_number` property.

In **Query Objects → Sales orders**, choose **Confirmed orders** and set **Order number from event** to `order_number`. In **Preview for a contact**, select each purchase in turn. Each journey should get its own order regardless of creation order.

### 20. Exclude invalid order numbers and offer shipping from 100

Enable **Branch on query result** in **Transitions**. Connect **Order not found** to **Finish**. The case-sensitive number must identify exactly one accessible order for this customer and company. A zero total still takes **Order found**.

Save **Total amount** in `last_order_total`. After **Order found**, add **Branch → Journey attribute → Greater than or equal to** with a threshold of 100. For multiple rates, use **Multi-Split**. An inclusive range of 100–150 accepts 150. The first matching range wins if they overlap. Compare amounts in one currency.

### 21. Show the currency and itemized order

Enable **Save order currency with the total** and **Save order items for email** in the query. Put `{{event.order_number}}` and `{{journey.last_order_total|money}}` in the subject and `{{journey.last_order_total_lines|order_lines}}` in its own paragraph in the body.

In **Preview**, choose the profile and select each enrollment in **Sample journey**. Check the product, quantity, unit price and line total after discounts and taxes. Formatting preserves the order currency without conversion. Changes to the order after the lookup leave the saved items intact.

### 22. Start a confirmation directly from Sales

Choose **Odoo record or relationship**, model `sale.order`, a change of `state` to `sale`, and the customer contact. Allow `amount_total` in **Additional shared fields**. Insert `{{journey.object_name}}` and `{{journey.object_amount_total|money}}` in the email. For items, enable **Use the order that started this journey** in **Query Objects**.

Check current values with **Preview record trigger**. Verify the previous state using an actual transition in the test database. Confirm the publisher can access the record and the subscribed profile belongs to the segment.

### 23. Recommend accessories when the catalog has matches

Add a tripod and battery in **Library → Collections** and choose their order. In **Query Collection**, filter by category from the purchase event. Save the list in `accessories`. Enable **Branch on query result** in **Transitions**. On **Items found**, insert `{{journey.accessories_names}}` in the email. Route **Collection empty** to a simple thank-you.

Check a matching and an unknown category with **Preview collection**. The step writes the result to the profile and journey. An empty result clears the previous recommendation.

## Email

### 24. Build a multilingual email from shared blocks

In **Library → Email templates → Design Studio**, choose brand styling, logo and signature. For paying customers, set **Show to** based on `plan`. Use **Otherwise show** to offer a product tour to everyone else. Insert support hours from **Snippets** with `{{snippet.support_hours}}`.

In **Languages**, add a Polish subject, message and inbox preview. When `locale` is `pl_PL`, the system tries `pl-pl`, then `pl`, then the default language. Clear the language override in **Preview** and compare **Desktop** with **Mobile**. Editing a shared block updates drafts. Published copies retain the old wording.

### 25. Measure clicks without a pixel and preserve a signed URL

In **Email → Tracking**, turn off **Track opens** and keep **Track clicks** on. Check the campaign switch. Turning it off disables both metrics for every email. Enable UTM parameters in the template’s **Links**. Put the full signed URL in **Direct links**.

Compare **Final destinations** with a test email in Mailpit. A normal link retains existing parameters and passes through the service. The signed address remains untouched and its clicks are untracked. A missing open does not prove that the message went unread.

### 26. Review an offer manually and handle a skipped message

In **Review**, check languages, substitutions and both outcomes of conditional blocks. Link validation checks syntax. Inspect the destination pages separately. Under **Email → Sending**, choose **Queue for review**. In **Delivery log → Awaiting approval**, inspect the content and choose **Approve email** or **Skip email**.

On the next **Branch**, check **Specific email → Skipped**. A missing delivery record does not count as a skip. Missing the **Additional required topic** skips only that message. Withdrawing general consent ends the journey.

### 27. Limit email frequency across overlapping campaigns

Set a step limit of two emails in 24 hours. If other campaigns have used that allowance, this step skips the email. For a common policy, set daily and weekly limits and minimum spacing in **Email service**. Allow a low-priority digest to wait.

In **Delivery log**, compare **Due** with **Frequency wait deadline**. If the next available time is too late, the message skips without an SMTP attempt. Transactional emails take priority and consume no global marketing allowance.

## Experiments

### 28. Choose between random paths and an A/B email

To send some contacts instructions immediately and give others a survey first, add **Random Cohort** with a 50/50 split. Leave **Keep the same path on re-entry** enabled for stable groups. Actual shares can differ in a small sample.

If only the subject changes, create two templates and choose variant B on the **Email** step. Keep other conditions constant and compare one metric, such as the share of messages with a click.

### 29. Test whether emails help customers activate

Use **Add experiment** to split the audience between instructions, a two-email sequence and **Holdout**, with shares of 40, 40 and 20. The control group goes straight to **Finish**. Set a goal of `trial_activated` within seven days of assignment. Activation after **Finish** also counts.

In **Path experiments**, compare **Converted** and **Pending**. If 37.5% of the instructions group and 25% of the control group activate, the difference is 12.5 percentage points. Wait for the observation period to end.

### 30. Route new participants to the best path

Select **Choose winner**, even on the holdout if appropriate. The decision is final. **Rollout** includes contacts who first reach the experiment after the decision. Earlier participants keep their assignments on re-entry.

For an automatic decision, configure **Winner selection → Automatic**, a cutoff and a minimum for each path in advance. Allow the last sampled participant a full observation window. With **No winner determined**, the original shares remain in effect. Check the reason in **Decision details**.

## Broadcasts

### 31. Send a one-time announcement to a CRM list

Under **Broadcasts → Recipients → Select from CSV**, match by `email` or `external_id`. External IDs are case-sensitive. Check matches and unknown rows in **Preview matches**, then select **Use matched contacts**. This creates a manual segment from existing profiles. Use case 1 to create profiles.

Check the audience estimate in **Review**. A customer who unsubscribes between preparation and delivery should receive no announcement.

### 32. Start at nine in the morning for each recipient

Choose **Schedule in each recipient’s time zone**, the date, 09:00 and a fallback zone. A contact in Tokyo becomes eligible before one in New York. Set **Schedule → Sending limit → Emails per minute** to 60. All workers for this broadcast share one rolling 60-second allowance.

For a large audience, 09:00 is the earliest possible send time. Pausing preserves the calculated schedule and the allowance already used.

### 33. Choose a subject using a sample of the list

For 100 eligible addresses, enable **Content → A/B test** with two templates and a tracked link in each. Set a 20% sample, click rate and 60 minutes of observation. In **Review**, expect ten recipients per variant and 80 waiting for a winner.

If statistical significance matters, enable that check and choose what happens when the result is inconclusive. Compare the final groups in the broadcast results.

### 34. Remind only people who missed the registration link

Open **Results → Most-clicked links**. Two visits by the same person give one unique recipient and two clicks. In **Content → Email preview**, a button and a text link with the same destination show identical counts. Recipients never see the badges.

In a new broadcast, select the previous one, **Did not click** and the exact registration URL. Clicking the program link still leaves the recipient eligible. Only SMTP-accepted messages with tracking for the selected link qualify.

### 35. Publish a digest every two weeks

In **Email → Recurring newsletters**, choose a segment, subscription topic and template. Select **Weekly**, interval 2, Monday, 09:30 and `Europe/Warsaw`. Review the calendar and choose **Start newsletter**.

Each issue uses the current template and selects eligible subscribers at launch. In **Issue history**, open the generated broadcast or check why a date was skipped, such as an overlap with the previous issue.

## API

### 36. Handle a repeated request from an online store

Use the public service address. In `POST /api/v1/identify`, supply `external_id`, a test address and a unique `request_id`. Check consent separately. In `POST /api/v1/events`, submit `profile_external_id`, `event_id`, `name` and `payload` for each purchase. If the connection drops, repeat the original request with the same identifier.

A 202 response confirms the request is queued. Follow the link in `Location` with the same permissions until processing completes. To start a campaign directly through `POST /api/v1/sends`, use `campaign_id`, `request_key` and the test contact’s `profile_external_id`. Omitting the contact may enroll the entire eligible audience. In **Journeys**, replaying a request should leave a single enrollment.

### 37. Send a customer a PDF invoice

In **Email → Transactional emails**, prepare a template with the key `invoice.ready` and order number `{{data.order}}`. Choose the posted invoice report and publish. In `POST /api/v1/transactional`, supply `template`, the customer’s external ID in `recipient`, a unique `request_id` and a `data` object with `order` and `report_id`. The latter holds the numeric invoice ID in Odoo.

Check the subscription, contact link to the document, matching address and report access. Look for enrollment in **API requests**, the sending outcome in **Delivery log** and one attachment of up to 2 MiB in Mailpit.

## Reports

### 38. See where participants are now

On a published diagram, click a step’s waiting count. Compare **Waiting journeys**, **Next check** and **Condition deadline**. One person with two waiting orders occupies one row. Click a count on an output of a **Branch**, **Multi-Split**, **Wait Until**, query, random cohort or experiment. The timeout and holdout are included.

Each output percentage uses the distinct contacts who took any output of that step as the denominator. One customer may take different paths on separate journeys, so percentages can add up to more than 100%. The summary refreshes once a minute while the diagram is in use.

### 39. Stop reminders after a purchase

Under **Email → Tracking → Conversion goal**, set `purchase` and three days from SMTP acceptance. In **Wait Until**, choose **Specific email → Converted** for that email and end the successful path. Connect the reminder to the timeout. A **Branch** can check an outcome already known on arrival.

Check the conversion count on the card. If two messages in the same campaign have that goal and both qualify, the latest eligible email gets credit. A click is optional for the step goal.

### 40. Calculate revenue after a first click

In campaign **Goals** or broadcast **Goal**, choose a purchase within seven days of the first click. Filter products by `sku`, specify the `amount` and `currency` fields and choose USD. A repeat click does not extend the window. Two matching purchases by the same customer for 125.50 USD and 90 EUR give one buyer and 125.50 USD in revenue.

In **View attributed events**, check the email, variant and reason for excluding an amount. Use **Reports** to compare accepted messages by send date and download **Export CSV**. **Conversion by email** counts distinct recipients per step, including those who bought after the reporting period within the window.

To revisit this analysis next week, use **Save period** and **Save report**. Reopen it under **My saved reports**. The dates stay fixed and the figures include conversions recorded since your previous visit. Colleagues maintain their own lists.

## Email service

### 41. Find a delay during a spike in opens

Set the public HTTPS address of the asynchronous service for pixels and links. The service also handles forms, subscriptions and the API. Odoo receives results in batches. Defaults allow one concurrent Odoo request, 250 distinct tracking targets per batch and a five-second interval. With three Odoo workers, try two concurrent requests while checking interface responsiveness.

In **Service queues**, compare the queue length, age of the oldest item and confirmations in the last 60 seconds. **Opens and clicks** includes repeat requests. A rising age with a steady rate of confirmations means older requests are still waiting.

### 42. Check why a buyer waited at Wait Until

**Incoming events** shows the overall queue. **Purchases** is its subset named exactly `purchase`. Do not add them together. Split the delay into time from service receipt to recording the event in Odoo and time from recording to branch selection. Compare the receipt, event and **View path**.

Even when many waits expire together, an event received by the service exactly at the deadline can qualify for the successful path later. The summary refresh time differs from the decision time.

### 43. Investigate four temporary SMTP refusals

In **Service queues → SMTP retries**, click **Waiting to retry** or **Retries exhausted (all time)**. In **Delivery log → Send attempts**, compare each refusal’s time, code and reason. After definite 4xx responses, the email waits 1, 5 and 15 minutes respectively from the preceding refusal. A fourth refusal ends retries. A 5xx triggers no retries. For **Unconfirmed**, check Mailpit before deciding manually.

If three different emails to one domain receive 4xx replies in a minute, new sends to that domain are spaced at least ten seconds apart. Normal speed returns after five minutes without further temporary refusals.

### 44. Increase volume while the mail server can handle it

Open **Schedule → Daily volume (UTC)** in a broadcast. Enable **Gradually increase daily volume**, set growth from 500 to 2,000 over four days and choose a 4xx threshold. On healthy days, expect limits of 500, 1,000, 1,500 and 2,000.

In **Daily limit history**, check the share of distinct emails with a 4xx and the reason for holding the limit. A hold allows sending at the previous level. A retry consumes no extra slot. After a successful retry, one email can appear in both the refused and accepted columns.

### 45. Trace an unexpected branch for half an hour

Under campaign **Schedule** or contact **Identity**, enable **30 min**. Choose the contact to follow one customer across campaigns. Choose the campaign to compare participants. Search Odoo and `oducustomer_service` logs for `OC_TRACE`. Match `journey_id` and `delivery_id` and identify mirrored entries by `trace_id`.

Compare the condition, selected output, next step and send decision. Tracing turns off after half an hour. When enabled in both places, it continues while either setting is active. To end early, select **Stop** in both places.

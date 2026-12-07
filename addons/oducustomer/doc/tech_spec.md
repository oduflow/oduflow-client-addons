# OduCustomer email architecture

## Ownership

One audience workspace per Odoo database. Odoo owns profiles, consent, events, reusable templates, publication, segmentation and the journey ledger. Native list and form views provide editing, preview, publication and reporting. The Oduflow service oducustomer-service runs the oducustomer_service asyncio process. It owns network timeouts, SMTP concurrency and reporting transport results. Neither Odoo HTTP requests nor background Odoo jobs open campaign SMTP connections. This stack has no dependency on queue_job or Customer.io.

## Scheduling and identity

Publishing freezes the ordered content and delay rules in a JSON revision. A single insert enrolls the eligible profiles for a one-time audience. Event entry and periodic segment entry use a unique campaign/profile pair. Audience, event and segment triggers admit each profile once per campaign. API campaigns admit each profile once per request key. Separate external event IDs make retrying ingestion idempotent. Goal events exit waiting participants. Fixed or random waits persist a computed UTC deadline, including trailing waits. The worker advances up to 64 due journeys in one database transaction. A condition on a step skips that step when the specified event is absent.

## Command and result channel

After a successful scheduling transaction the Odoo bus sends a wake signal on a database-specific channel. The worker reads its channel and websocket version through an authenticated JSON-2 call and subscribes using the matching Origin. Notifications carry no email content. The ten-second fallback poll also handles due timers; membership refresh runs roughly once a minute. A delivery batch has at most 16 entries. Authorization and completion use batched JSON-2 requests. SMTP connections run concurrently with a 30-second per-message deadline. A unique database claim and row locks coordinate simultaneous instances.

## Recovery

Pending rows may be claimed. A claimed row has a five-minute lease and can safely return to pending if authorization never happened. Authorization rechecks the claimed address, global and topic consent and goal exit immediately before handing work to the transport. A service interruption after authorization leaves an uncertain SMTP outcome. On lease expiry the delivery becomes unconfirmed and its journey requires review. It is never automatically retransmitted. A late receipt with the matching claim can complete it. A preference change after network handoff cannot recall an accepted email.

## Boundaries for this release

Recipients use synthetic addresses at example.test and its subdomains. The only configured worker SMTP destination is the team's capture-only Mailpit. SMTP acceptance, counts and journey progress are available in Odoo. Odoo records public pixel requests and tracked link visits. Bounces and inbox delivery receipts require a provider integration. The visual workflow designer supports forward branches and shared continuations. An ESP transport remains future email work. Other messaging channels are outside scope.

Authenticated event ingestion uses POST /json/2/oducustomer.event/track with profile_external_id, event_id and name. The API requires Customer Marketing permissions. The synthetic runtime uses a worker RPC key for bus_settings, refresh_segments, claim_batch, authorize_batch and finish_batch. Lease and status transitions are covered by the Odoo module tests.

## Engagement and API contract

Tracking targets are bound to a single delivery before handoff. Reclaiming a lease reuses the same tokens. Each eligible static destination has one target per delivery. An independent open token serves a 1×1 transparent GIF. GET increments the target atomically; HEAD leaves counts unchanged. Clicks return HTTP 302 to the stored destination, preserving query and fragment. Marketing users can inspect counts. The endpoint does not collect IP addresses or user agents in the engagement record. Web server access logs are separate.

POST /json/2/oducustomer.send.request/send requires Customer Email API Sender. Use campaign_id and request_key, plus profile_external_id for an individual send. Publish an API request campaign with one email step for a single transactional message. Global and topic consent, synthetic-recipient restrictions and Mailpit routing apply to all sends. The request, enrollments and bus wake commit together. Replaying a request returns the same request_id and enrolled count. Reusing the key for another recipient or campaign raises a validation error.

## Email experiments

Publication creates two read-only variant records for each experimental email step and snapshots both subjects and bodies in the campaign revision. Variant assignment hashes the published step ID and the internal profile ID using SHA-256. The first eight bytes modulo 100 determine whether the profile receives B according to its configured share. The chosen variant belongs to the delivery, so retries reuse the same content and repeat API enrollment retains the same assignment. Revisions published before this feature use their original email.

Variant reporting counts prepared and accepted deliveries. Open and click rates use distinct accepted deliveries with at least one corresponding tracking request divided by accepted deliveries in that arm. An empty arm reports zero counts and rates. These metrics describe observed requests. The operator chooses a winning template for subsequent campaigns.

## Campaign performance

The report groups accepted delivery records by campaign. The period applies to claimed_at, which is refreshed at send authorization. Inclusive local calendar dates become a half-open UTC interval using the user's time zone. Engagement is cumulative for that cohort. Opened and clicked are separate existence predicates on tracking targets with positive hits. All percentages use accepted email counts. Aggregate percentages use pooled counts across campaigns. The detail action uses the same domains and Odoo read permissions as the summary. CSV exports the applied client snapshot, includes campaign IDs and quotes spreadsheet-sensitive names.

Saved report records persist the name and two inclusive calendar dates. Marketing access is scoped to the creator for all four CRUD operations. The database enforces name uniqueness per creator, a trimmed name of 1–100 characters and an ordered period with a representable exclusive upper bound. Reopening runs the performance query in the current user's time zone with current delivery data.

## Reusable email content

A design block contains a shared, sanitized HTML fragment. An ordered template placement references a block with deletion restricted and specifies before or after the message body. Each placement group follows sequence order, with record ID breaking ties for stored rows. A template copy retains placements referencing the same blocks. Archived blocks remain available to existing placements. Preview composes the block fragments with the template body before personalizing the result. Publication snapshots the composed HTML independently for the primary and alternate templates. Delivery uses those snapshots with the existing personalization, tracking and preference-link pipeline.

## Workflow branches

The designer edits draft step records. A branch evaluates grouped conditions or its original single predicate and has two distinct forward destinations. A blank branch destination ends the journey. An email or wait follows its explicit destination, ends when configured, or falls through in sequence and ID order. A skipped conditional email or wait follows the same outgoing edge. Schedule rejects unreachable steps, self or backward edges, cross-campaign targets, missing event names, and engagement branches in campaigns with tracking disabled. Duplicate remaps explicit links to the copied steps.

Publication stores zero-based destination offsets, with the revision length denoting completion. Older revisions without explicit edges fall through. Under the existing journey row lock, the runner evaluates the predicate and persists the next cursor and visits in the same transaction as the wait or delivery. Event predicates match a profile's recorded event name. Engagement predicates use positive tracking hits on the latest accepted delivery of this journey. No previous accepted delivery yields No. Later events and hits do not reevaluate a past decision. Branching revisions record visited and skipped steps, decision outcomes and database timestamps. The unique journey and step pair enforces a single visit. Historical linear journeys have no recorded path.

## Conditional waits and calendar windows

Publication freezes the rule groups, comparisons and referenced message positions. Rules in a group share its integer number. The default combination is OR across groups of AND rules. The alternate combination is AND across groups of OR rules. Each rule supports negation. An ordinary step skips to its usual successor if its condition fails. A branch selects Yes or No immediately. For existing branches without rule rows the original predicate remains active.

Attribute rules read a top-level key from profile attributes, the original entry event payload or the effective journey attributes. Equals and Contains compare scalar values as text, case-sensitively. Exists accepts any non-null value. Other sources check a named profile event, membership in a specified segment, or an earlier email in the same enrollment. A message rule checks SMTP acceptance, an opening request or a link click on any tracked link in that email. Publication validates message order and tracking settings. Duplicating a campaign remaps the chosen message to the corresponding copy.

Single-path Wait Until requires rules, two distinct destinations (one may finish), and a timeout from 1 to 5,256,000 minutes. The first evaluation sets one UTC deadline. The cursor stays on the step while waiting. A first tracking hit or profile event can wake the worker. Other changes are checked on the next scheduled evaluation, normally within 30 seconds plus worker polling latency. After the deadline, recorded events and tracking hits are compared with the deadline. Mutable profile attributes and segment membership are unavailable for retrospective matching and each such rule evaluates false, including negated rules. The recorded outcome is matched or timeout. Once recorded it is final.

Time Window accepts a weekly set of start days, an IANA zone and minute-resolution local opening and closing times. Opening is inclusive and closing is exclusive. An end earlier than the start spans midnight. The end may be 24:00. The runtime checks real UTC minutes against the local calendar, including both occurrences of a repeated hour. Outside the window it stores the next opening as the due time and keeps the cursor on the card. Recovery rechecks the window before advancing. The window gates progression to the following step. SMTP acceptance itself can occur later.

## Named routes

Multi-Split and Random Cohort publish an ordered list of path names and ports, with each port mapped to a forward cursor or the end of the revision. The order is sequence followed by route ID. Multi-Split uses the existing condition evaluator for a single attribute comparison or segment membership per row. The first qualifying route wins. An empty result selects All others. Route edits lock the draft campaign. Duplication remaps the destination of every route to the new campaign and preserves its name.

Random Cohort validates two or more positive whole shares totaling 100. Even distribution gives one extra point to the earliest rows until the remainder is used. A SHA-256 hash of the published step ID and profile ID selects a bucket from 0 to 99. With sticky assignment disabled the enrollment ID replaces the profile ID. Cumulative share intervals select the path. Separate API requests can enroll the same profile again. Retries with the original request key return the same enrollment. A duplicated campaign has its own seed. Each completed decision stores the selected name and destination with the visit under the journey lock.

## Per-email dispatch policy

Publication snapshots the sending mode, additional required topic ID and rolling count and hours. Missing policy data defaults to automatic sending with campaign consent and no frequency check. Queue for review creates a non-claimable draft delivery and parks its journey. Marketing users can approve or skip it from the delivery record. Both decisions lock the draft, record the reviewer and timestamp, and are idempotent. Approval moves it to the normal pending queue. Manual skips, suppression, a missing step topic and a reached cap continue from the published successor and record a reason. Global consent withdrawal, loss of campaign topic, a recipient address change at authorization or a campaign exit event ends the journey.

The authorization transaction versions the profile row for every send to serialize concurrent reservations under repeatable read. A capped step counts the profile's sending, accepted and unconfirmed deliveries across campaigns since the start of its rolling interval, exclusive of the lower boundary. It uses the SMTP authorization time in claimed_at, with due as a fallback for historical rows missing that timestamp. A zero cap disables enforcement for that step. Uncapped emails still contribute to later capped steps. The worker's SMTP transport and API contract are unchanged.

## Path experiments

An experiment reuses weighted forward routing with a stable bucket per published step and profile. Publication requires a named success event, a 1–365 day window, positive whole shares totaling 100, exactly one holdout ending at Finish, and a destination for every treatment. The revision stores the metric, allocation, route IDs and edges. An experiment adds no mail to the control path. Preceding steps and other campaigns retain their own behavior. Re-entry follows the same path and may run treatment steps again. A new copy of the campaign starts a separate experiment.

A visit stores the assigned route ID and a database UTC timestamp in the transaction that advances the cursor. The reporting model groups visits by route and profile and uses the earliest entry. An event matches when its name equals the configured name and its recorded time falls in the half-open interval from first assignment through the configured duration. Each profile can convert once per experiment. The calculation still includes events recorded after journey completion. The event ingestion method timestamps each accepted event at its insert statement, and a retry preserves the original record.

Each published path has a result row even before enrollment. Pending counts unconverted profiles whose window is still open. Conversion divides converted profiles by profiles first assigned during the experiment. The difference is the observed rate minus the control rate in percentage points and requires assignments in both groups. Existing email-variant results continue to use their separate delivery metrics.

A campaign editor selects a winner on a published path result. The decision records the route, operator and UTC timestamp once for that experiment. Repeating the same selection is idempotent. A different second selection is rejected. Publishing a copy starts with no decision. Assignment transactions take a shared row lock on the experiment step, so the winner update and first exposures have a defined order across workers.

After selection, earlier participants continue on their original recorded routes. A profile reaching the step for the first time receives the winner, including when its journey was already waiting upstream. The rollout counter counts these distinct profiles. They are excluded from the experimental rates, pending observations and holdout comparison. The first experimental visit still anchors the goal window for every original participant.

## Journey attribute writes

Set Journey Attributes publishes a map of distinct trimmed destination keys to fixed strings or top-level source keys on the profile, entry event or current journey. A published assignment belongs to the immutable step revision. Copying a campaign copies its assignments into editable rows. At runtime every row reads the pre-step values. Missing and null sources preserve the destination. Other values retain their JSON type, including false, zero, objects and lists.

Each enrollment stores its own JSON overrides. Effective attributes overlay the original API request attributes with these overrides. Enrollments without an API request start empty. All journey-attribute predicates use the effective map. The worker advances the locked journey, records the visit and writes the overrides in the same transaction. A successful assignment records Attributes set. An unmet condition or an entirely missing set of sources records Skipped. On the participant path the attributes are read-only.

## Workflow events

Send Event freezes a trimmed name, an optional target profile and either a JSON object or a map of property assignments. Attribute rows read the source participant's profile, triggering event and effective journey attributes, regardless of the target. Missing and null source values are omitted. An empty properties object is valid. The preview resolves the same configuration for a sample enrollment without invoking event ingestion. A campaign may publish with a Send Event step as its only action.

Event insertion, downstream enrollment, wait notifications, goal exits, the source visit and cursor advancement occur in one Odoo transaction. The database enforces one emission per source enrollment and one-based step position. A replay returns the original event, payload and timestamp and skips dispatch. A distinct enrollment can emit independently. Workflow events and external events share the ingestion path. Event-triggered campaigns retain their existing membership uniqueness per campaign and profile. A source campaign that emits its own exit event on the current profile records the visit and exits before executing another step. A skipped Send Event step records only its visit.

## Automatic experiment decisions

Manual selection is the default for new and existing experiments. Publication in automatic mode requires a future UTC enrollment deadline after the campaign start and a positive per-path minimum (default 100). A profile enters the statistical sample only if its first visit precedes the deadline. After-close first visits remain sticky and use the original allocation until a winner exists. These profiles and post-selection rollout profiles have separate counters. The per-profile goal window remains anchored to the first experimental visit.

The service's authenticated segment refresh polls up to 16 due experiment steps in deadline order. The first pass takes an exclusive step lock, skipping busy steps, and records the last sampled window end. First assignments hold a shared step lock until commit. A later poll takes a fresh snapshot, rechecks maturity even for converted profiles, and records exactly one decision. This works without further arrivals. Decisions, cohort counts and UTC timestamps persist in Odoo. The original decision evidence remains available after an inconclusive automatic result and a subsequent manual selection. A copy retains the mode and minimum and requires a fresh deadline.

Under independent profile outcomes, the fixed-sample comparison uses a one-sided Hoeffding bound with Bonferroni correction across all ordered pairs at family-wise alpha 0.05. For K paths and sample sizes n and m, the required margin is sqrt(0.5 × (1/n + 1/m) × ln(K × (K−1) / 0.05)). Rates are proportions. Every path must reach the configured minimum. The top conversion rate must exceed every other rate by strictly more than its pair’s margin, including comparisons with the holdout. The report freezes the counts used for this decision and displays margins in percentage points. Insufficient sample, ties and insufficient separation leave allocation unchanged. [Hoeffding bound for independent bounded sums](https://people.eecs.berkeley.edu/~bartlett/courses/281b-sp08/13.pdf#page=2)

Ordered Wait Until freezes 1–19 uniquely named paths and one timeout destination. Each condition path stores its condition groups, match mode, port and destination. The published order follows sequence then record ID. Each evaluation takes the first matching path even when another match is observed in the same pass. At or after the deadline the existing cutoff rules apply before the timeout fallback. A matched visit stores its frozen path name. A timeout stores the timeout outcome. Both clear the deadline and advance in the same worker transaction. Existing single-path revisions retain their matched and timeout ports. Duplicating the campaign remaps route destinations and earlier-email references to the new steps.

An ordered wait path may instead publish a top-level entry event payload key and a signed offset in minutes. This requires an event-triggered campaign. At uses zero and Before/After accept 1 to 5,256,000 minutes. The runner reads the enrollment’s original event. The accepted format is an ISO calendar date and time with hours and minutes, optional seconds with up to six fractional digits, and Z or an explicit ±HH:MM offset. Date-only, zone-free, non-string, absent and unrepresentable values leave this path unavailable. Convert to UTC, apply the offset and round fractional seconds up to the next whole scheduler second.

A target qualifies at or after its instant if it is at or before the persisted wait deadline. On a delayed poll, a target beyond that deadline cannot win. All eligible paths compete in the published priority order. While waiting, the next due time is capped by the earliest future target and the deadline. The presence of condition paths also retains the regular condition polling interval. The service processes due enrollments on its next poll.

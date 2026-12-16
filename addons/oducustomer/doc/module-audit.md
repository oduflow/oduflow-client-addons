# OduCustomer: Module audit

## Scope and provenance

Codex reviewed Odoo worker occupancy and external request bursts on 2026-12-07 UTC. The source was the clean checkout of revision `4c12baf`, module `oducustomer` version `20.0.1.0.0`, including its Python email service and gateway configuration. This report is the only repository change. Of the six addon manifests, only OduCustomer owns the requested runtime.

## Summary

Three high-priority findings concern direct integration traffic, audience expansion and workflow scheduling. Three medium-priority findings concern the preference page, work inside delivery claims and competition between background tasks. Public tracking and SMTP already run in the service. Its single-connection default limits simultaneous service RPCs. It cannot limit independent integration clients, the duration of a transaction or the database work performed by a single request.

## Coverage

| Area | Scope and evidence |
| --- | --- |
| Public HTTP and authentication | Reviewed both controllers, the old-host tracking router, preference template, integration groups and JSON-2 methods. The worker serves the pixel and redirect locally. Deployments without the old-host rule pay an Odoo request for each legacy redirect. |
| Background and transactional work | Traced worker scheduling, retries, catalog sync, event and send admission, segmentation, claims, consent, Wait Until, experiments and acknowledgement. Measured selected ORM methods in an isolated installation. |
| Operator UI and data access | Reviewed campaign counters, segment member action, performance, experiment results and monitor polling. No UI change or new browser test. The administrator monitor reads one snapshot about every ten seconds per open form. |
| Installation and tests | Used a fresh Odoo 20 installation with the module and its dependencies. Upgrade, uninstall, multi-company behavior, translation completeness and a general security review were outside this load analysis. |
| Capacity | Production traffic distribution, shared database contention, external HTTP latency, large analytics histories and disk-backed commit latency remain unmeasured. |

## Findings

### oducustomer-001 · High · Integration calls enter Odoo directly

**Confidence high.** Authenticated `oducustomer.event/track` resolves a profile, records one event and evaluates every matching event campaign. It also checks waiters and goals and wakes the service. `oducustomer.send.request/send` performs enrollment before returning the final count. With no profile it may enroll the entire audience. Event IDs and request keys prevent duplicate effects, but each external call still occupies an Odoo request. The scope of the API sender key differs from that of the event caller. See `addons/oducustomer/models.py:115–195`, `send_request.py:24–86`, `conditions.py:430–445` and `doc/admin_guide.md:9` (paths below are relative to the addon).

**Change and verification.** Offer an authenticated service ingress with durable acceptance, separate event and send permissions, bounded queues and the existing shared Odoo connection limit. Give clients a stable receipt and status lookup. The synchronous send method currently returns the actual enrollment count; preserve that contract during migration. Batch individual events with their IDs, payloads, actor, capture times and per-profile order. Summing them would lose business meaning. Apply flow control before storage fills. Test identical and conflicting retries, restarts, invalid profiles, trigger-relative waits and goal exits while events are queued. Measure interactive Odoo latency during a burst as well as time to drain.

### oducustomer-002 · High · Whole audiences repeatedly pass through one transaction

**Confidence high.** Scheduling an audience or segment campaign and a segment-wide API send materialize profile IDs in Python, send them back to PostgreSQL and insert all enrollments synchronously. Every segment refresh repeats this for **all** running segment-triggered campaigns, including unchanged ones, before processing due experiments. Manual single-profile eligibility also loads the membership list to intersect it with one profile. Opening the segment member list builds a domain containing the full list of matching IDs. See `models.py:245–272,441–484,895–905`.

**Change and verification.** First change single-profile membership to a point query and use a relational domain for the member list. Then persist admission work at publication or API acceptance and process bounded, resumable pages under the service budget. Define the membership snapshot for “Current audience” at publication so paging cannot silently change who enters. Process changed profiles or memberships for segment-entry campaigns, with a paced reconciliation pass for edits and imports. Preserve consent rechecks and the existing uniqueness criteria, including legitimate re-entry on a different API request. Verify restart mid-page, concurrent segment edits, audience changes during publication, and a no-change refresh on 100,000 profiles.

### oducustomer-003 · High · A workflow backlog can look idle

**Confidence high.** A claim advances at most 64 due journeys and returns at most 16 emails. The worker sleeps up to ten seconds on an empty email result in the absence of a bus wake, even when many more journeys are due. Condition waits can request reevaluation every 30 seconds; each candidate path may perform further queries. Advancement also reads the profile’s entire event-name history before checking whether the step needs it. In a wait-only backlog the no-wake polling cadence permits at most about 6.4 evaluations per second before processing time. Increasing RPC concurrency does not parallelize this claim loop. See `models.py:722–760,919–967`, `conditions.py:319–356,387–445`, `deploy/oducustomer_service/worker.py:184–212`.

**Change and verification.** Return workflow progress and whether due work remains separately from the SMTP jobs. Give the worker a bounded processing time per turn and share turns fairly with tracking and sends. Wake on relevant events, set deadlines explicitly, and reconcile mutable profile and segment conditions periodically in pages. Fetch only the event names required by the revision. Measure oldest due journey, time to honor deadlines and interactive latency with a mixture of waiting journeys and ready emails. Preserve branch priority and cutoff semantics.

### oducustomer-004 · Medium · Preference page requests still reach Odoo

**Confidence high for the path; actual traffic volume unknown.** Each message includes a preference link on the Odoo hostname. GET looks up an indexed token, loads topics and renders a personalized form. POST also writes consent and its audit history. Link previews can generate GET traffic without a user saving anything. The deployed tracking rule matches a different prefix. See `controllers.py:5–39`, `models.py:28–60,1000–1002`, `deploy/oducustomer-20-legacy-tracking.yml:5–7`.

**Change and verification.** Measure GET and POST separately. If GET traffic is significant, put that route on the service and serve a locally maintained, access-controlled view of the profile’s preferences. Keep confirmation of a successful preference change tied to effective suppression. A delayed unsubscribe behind a large tracking backlog could permit another send. Preserve token confidentiality, CSRF, existing links and private response headers. Test opting out while an email is claimed and during an Odoo outage.

### oducustomer-005 · Medium · Delivery RPC batches contain substantial per-message work

**Confidence high.** Claim rewrites each tracked HTML body and creates one tracker per new distinct destination plus a pixel when enabled. Authorization and completion take lists but iterate individual deliveries. Authorization also serializes decisions on the profile row. Recovery of expired claims and uncertain sends shares the claim transaction and lacks a page limit. See `tracking.py:117–146`, `models.py:938–1004,1008–1080`, `email_policy.py:105–137`.

**Change and verification.** Parse reusable link structure once per published email variant, batch target creation and profile checks, and page recovery work separately. Keep token reuse across lease recovery and keep the final address, consent, topic and frequency decision transactional in Odoo. Test duplicate destinations, two sends for one profile and an unsubscribe between claim and authorization. Compare SQL statements per 16 emails on the same fixtures.

### oducustomer-006 · Medium · One slow task delays other service work

**Confidence high for scheduling; delay under production conditions unmeasured.** Settings, catalog, tracking export, segment/experiment refresh, claims and completion are awaited in the same control loop. It waits for the entire SMTP group, including slow recipients, before scheduling the next tracking export. The async HTTP listener can keep capturing hits during that delay. At the defaults, even uninterrupted export has a ceiling of one wave of 250 distinct targets per five seconds. A burst of 100,000 distinct targets needs 400 waves, roughly 33 minutes, before overhead; repeated hits on one target aggregate. A global oldest-pending timestamp defers expired waits across campaigns when a timely hit could still be queued. See `deploy/oducustomer_service/worker.py:87–108,149–225`, `deploy/oducustomer_service/spool.py:70–98,124–135`, and `models.py:923–935`.

**Change and verification.** Decouple SMTP completion and periodic scheduling, retain one shared Odoo request budget and allocate turns to tracking, delivery and maintenance. Bound transaction time before considering more connections. Track queue age by work type and restrict the deadline guard to affected journeys or partitions when evidence supports a safe watermark. Verify that delayed SMTP, one retrying export or a large audience refresh leaves the other queues progressing without violating event-time decisions.

## Validation

Local Docker containers ran Odoo 20 and PostgreSQL 17 in a loopback-only network namespace. The database was initialized from the addon with synthetic data, with two CPUs per container and temporary PostgreSQL storage. SMTP and the delivery service were absent. The functional run used `odoo -d audit -i oducustomer --without-demo=all --test-enable --test-tags=/oducustomer --max-cron-threads=0 --stop-after-init`. Odoo reported 58 tests, zero failures and zero errors.

The timing probes used `odoo shell -d audit --no-http --max-cron-threads=0`, subscribed example.test fixtures and a matching integration role. SQL generated 100,000 profiles, including 10,000 in a smaller segment. Measurements cover one method call, ORM cache invalidation before timing and a flush at the end, in a single rolled-back transaction. They exclude HTTP, concurrent clients and commit latency. The first preliminary worker probe correctly failed until the fixture received the delivery-service group.

| Operation | Elapsed | SQL statements |
| --- | ---: | ---: |
| Publish, 10,000 matching profiles | 0.149 s | 12 |
| Publish, 100,000 matching profiles | 1.402 s | 11 |
| Refresh unchanged 100,000-member segment, two passes | 0.301 / 0.286 s | 6 each |
| Check one manual membership out of 100,000 | 0.288–0.405 s | 12 |
| Equivalent profile + segment + consent point query | 0.001 s | 1 |
| New event matching one 100,000-member manual campaign / identical retry | 0.255 / 0.001 s | 21 / 4 |
| Segment-wide API send / identical retry, 100,000 enrolled | 1.565 / 0.001 s | 7 / 5 |
| Claim returning 16 two-link emails / authorize 16 / finish 16 synthetic results | 0.084 / 0.017 / 0.003 s | 145 / 97 / 17 |

A separate wait-only fixture scheduled 1,000 participants at an unsatisfied event condition. Two consecutive claims returned zero emails. Each used 73 SQL statements in 0.022 s and advanced 64 distinct participants; 936 and then 872 participants had never been checked. The first attempt at this additional fixture exhausted the 550 MiB temporary PostgreSQL filesystem after repeated rolled-back large fixtures. The 1,000-waiter result came from a freshly initialized isolated database.

## Remediation and follow-up

Start with point membership, then durable integration admission and paged enrollment. Address wait-only scheduling in the same release planning cycle. Track the oldest accepted integration request, oldest due journey, service RPC latency by method and interactive Odoo latency. Size any throughput changes against those measurements.

Ordinary performance reports already use grouped database counts, the detail action returns a domain, and the CSV is built from summaries in the browser (`performance.py:43–105`, `static/src/performance/performance.js:106–120`). The path experiment view joins visits and events and can run inside automatic winner selection (`path_experiment.py:168–215,408–476`). Profile its query plan with realistic history before adding stored rollups. The administrator monitor, report rendering and low-volume configuration calls are lower priorities than the measured paths above.

## Implementation follow-up

The findings above describe 4c12baf. Changes through 38acf75 introduce scoped durable ingress, external consent forms, bounded enrollment and reconciliation, targeted event lookup, link plan reuse, paged recovery and independent SMTP scheduling. The public development Odoo frontend requires a separately verified VPN cutover. The original measurements remain a baseline.

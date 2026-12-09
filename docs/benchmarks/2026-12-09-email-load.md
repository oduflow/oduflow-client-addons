# Email reactions after a 10,000- and 100,000-contact campaign

## Workload

On 9 December 2026 UTC, two disposable Odoo 20 databases ran the published workflow **Load offer → Wait Until → Branch → Receipt** from revision a3d9e00. Both the purchase path and the timeout path led to Branch, which checked conversion on Load offer. A positive result sent a receipt. Each database had one campaign, one journey per synthetic contact, an open pixel and a shop link per initial email. All mail went to an isolated Mailpit.

The measurement starts after the initial send. The fixture bulk-created the equivalent accepted deliveries, registered tracker tokens in the private SQLite catalog and parked the contacts on Wait Until. A test sender used the worker's MIME builder and 24 persistent SMTP connections to deliver every initial message before the burst. The worker's normal HTTP ingress, private RPCs, workflow execution, summary refreshes, SMTP authorization and follow-up deliveries handled the entire measured phase. The initial send bypassed the scheduler. Its duration measures fixture preparation only.

- Tracking export used one Odoo request at a time, 250 distinct tokens per batch and a five-second interval. The service bus had its own WebSocket. The Odoo process used its threaded HTTP server, with cron disabled. PostgreSQL 17 used tmpfs for data. The Docker VM shared 10 CPUs and 15.7 GiB of RAM. These measurements cover an isolated development machine, one campaign, a warm browser and local network latency.
- The generator used up to 32 concurrent requests on the private network. Every tenth recipient opened, every fiftieth clicked, and every hundredth submitted one purchase to the queued events API. GETs required a pixel or the expected redirect. Purchases required HTTP 202. The generator never followed the shop redirect.
- The fixture set the common Wait Until deadline to 60 seconds after activation. For contact p100 it set a four-second deadline and submitted that purchase first. An 11-second PostgreSQL lock on event inserts deliberately delayed application. A separate observer verified that p100 had no purchase in Odoo after its deadline. The lock is included in elapsed times for both runs.
- The tracking spool was sampled every half second, including outstanding export batches. Diagram timing used a logged-in marketer in Chrome. It measured from clicking Workflow designer on a loaded campaign form until the converted counter appeared. An independent database connection sampled the saved summary timestamp. The observations below use one run per size.

The default export has a nominal ceiling of about 50 distinct tracking tokens per second before RPC and scheduling time. For 100,000 distinct tokens this is roughly 33 minutes of export at that ceiling. This is a capacity estimate. The 100,000-contact test generated 12,000 tracking requests, each to a distinct token, plus 1,000 purchases on the separate events API.

## Observations on the original release

| Measure | 10,000 contacts | 100,000 contacts |
| --- | ---: | ---: |
| Initial messages accepted by Mailpit | 10,000 | 100,000 |
| Open GETs / click GETs / purchase POSTs | 1,000 / 200 / 100 | 10,000 / 2,000 / 1,000 |
| Time to admit the HTTP burst | 0.35 s | 3.51 s |
| Peak tracking requests pending | 1,200 | 12,000 |
| Maximum observed oldest tracking request | 30.48 s | 309.10 s |
| First observation of an empty tracking queue, from burst start | 31.27 s | 313.04 s |
| Maximum confirmed tracking requests in a rolling minute | 1,200 | 3,000 |
| All purchases applied in Odoo, from burst start | 11.66 s | 17.27 s |
| Warm diagram before burst, median (samples) | 45.5 ms (16) | 35 ms (4) |
| Warm diagram from burst through queue drain, median / P95 (samples) | 40 / 49 ms (7) | 34 / 231 ms (63) |
| Final Wait Until matched / timed out | 100 / 9,900 | 1,000 / 99,000 |
| Final Branch Yes / No | 100 / 9,900 | 1,000 / 99,000 |
| All journeys completed, first five-second progress sample | 86.84 s | 1,732.34 s |
| Captured messages including purchase receipts | 10,100 | 101,000 |

Every contact had exactly one visit to each decision. We compared tracker hits with the expected contact IDs, checked the exact receipt recipients and inspected three initial MIME bodies per size. The saved first Email card showed 10% opened, 2% clicked and 1% converted in both campaigns. [Time-series samples](2026-12-09-email-load.csv)

The p100 purchase reached the service before its four-second deadline and was still absent from Odoo after the deadline in both tests. The 100k wait recorded a match at 09:43:20.518 UTC for a deadline of 09:38:16 UTC. The contact subsequently took Yes and received a receipt. The worker uses one earliest-pending timestamp across tracking and incoming profile events to protect expired waits. Older unrelated tracking can therefore delay a conversion-only wait even when its purchase has already been applied. All negative controls had simultaneous deadlines in this test, so their completion time includes a deliberately synchronized wave of 99,000 timeouts.

## Summary refresh under a burst

While the 100k tracking queue drained, successive saved summary timestamps were up to 107 seconds apart. A PostgreSQL activity sample caught the delivery/engagement outer join still executing after 46.21 seconds. The worker logged a summary retry after its 30-second RPC timeout. EXPLAIN showed a nested-loop left join. PostgreSQL still estimated one positive tracker after a burst that produced 12,000. The cached diagram and the worker’s computation have different latency characteristics.

The revised SQL uses independent grouped delivery and engagement counts in a single UNION ALL statement. The engagement arm uses an inner join, allowing PostgreSQL to look up deliveries for positive trackers. In a separate transaction on the completed 100k database, we saved the hit counts, zeroed them, ran ANALYZE, then restored them to reproduce the stale estimate. In that transaction the old aggregate took 28.013 s, the revised aggregate took 52.441 ms and the bidirectional comparison returned zero discrepancies. The transaction was rolled back. Two full worker summary recomputations that wrote a snapshot took 0.469 s and 0.338 s and returned the same complete payload.

The new on-demand period comparison used this same campaign in the marketer's security context. With the fixture's initial claim times set to its synthetic send time in a rolled-back transaction, the report returned 100,000 distinct offer recipients, 1,000 conversions and 1,000 receipt recipients in 202 ms. A separate three-person campaign went through the normal scheduler and SMTP path. Chrome showed one converted contact out of three for the initial offer and one out of one for the second offer. Mailpit held the seven expected messages.

## Replay with the revised summary

After all original journeys finished, the same service and 100k database received 10,000 more opens and 2,000 more clicks on previously untouched tokens. We kept the default single RPC connection and 250-target / five-second export. This replay isolated tracking and summary work from purchase processing and workflow timeouts. Its tracking queue drained in 242.57 s from burst start. The oldest request observed was 238.18 s. There were no summary retries during this replay.

| Saved snapshot, UTC | Distinct opens | Distinct clicks | Converted |
| --- | ---: | ---: | ---: |
| 10:09:41 | 10,000 | 2,000 | 1,000 |
| 10:10:41 | 12,500 | 2,500 | 1,000 |
| 10:11:41 | 14,792 | 2,958 | 1,000 |
| 10:12:41 | 17,292 | 3,458 | 1,000 |
| 10:13:42 | 19,792 | 3,958 | 1,000 |
| 10:14:43 | 20,000 | 4,000 | 1,000 |

All five observed refresh intervals were 60–61 seconds. A final independent count confirmed exactly 20,000 open tokens and 4,000 click tokens, each with one hit, and all 100,000 journeys still completed. A remaining optimization is to gate expired waits by the kind of evidence the condition needs, while preserving deadlines and the priority of competing paths.

A subsequent isolated regression run on 20.0.1.39.0 held 1,000 opens and one click pending. The purchase-only journey chose its purchase path 1.16 seconds after its deadline. The mixed journey waited for tracking and chose its higher-priority click. These measurements used three contacts. See the [deployment journal](../../log/2026-12-09-oducustomer-20-email.md).

The [full 100,000-contact repeat](2026-12-09-wait-until-100k.md) measures the deadline change on the original workload.

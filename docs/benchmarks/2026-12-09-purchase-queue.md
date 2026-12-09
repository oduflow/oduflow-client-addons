# Where a purchase waits before its workflow branch

Two disposable Odoo 20 databases ran the [100,000-contact campaign](2026-12-09-wait-until-100k.md). Each started with 100,000 offers captured by its own Mailpit. The service received 10,000 opens, 2,000 clicks and 1,000 distinct purchases through its HTTP endpoints. As in the preceding benchmark, an 11-second lock on event inserts deliberately held the first purchase across its four-second Wait Until deadline. The other contacts shared a 60-second deadline.

## Measurement boundaries

For each of the 1,000 purchases, we joined the following UTC timestamps by the synthetic event ID and the contact's journey. PostgreSQL commit timestamps were enabled only in the two disposable databases.

| Time | Recorded by |
| --- | --- |
| A. Service intake | SQLite ingress receipt, captured when the service accepted the purchase |
| B. Dispatch to Odoo | An isolated aiohttp trace on the JSON-2 request header send, after obtaining an HTTP connection. Events in one batch share this timestamp. |
| C. Purchase committed in Odoo | PostgreSQL commit timestamp of the purchase row's transaction |
| D. Wait Until choice committed | PostgreSQL commit timestamp of the matched visit at published step 2 |

Queue time is B − A. Dispatch through committed write is C − B, including the network, database locks and transaction execution. The delay from a visible purchase to a visible branch is D − C. The end-to-end delay is D − A. The Odoo event's create_date preserves A, so it cannot identify C. The earlier benchmark used the visit creation timestamp for the end of the interval. This report uses the commit of that visit. Each percentile is computed on the 1,000 individual intervals for its row.

The baseline used the deployed indexed addon (20.0.1.40.0), worker bld-7072d663d5a6, threaded Odoo and one service connection. The second configuration used three Odoo HTTP workers, a separate Odoo bus listener on 8072 and two private HTTP connections in worker bld-637cb46e5f32. That image dispatches queued purchases concurrently for disjoint contacts. Each call accepts up to 32 rows. Tracking retained the same 250-target limit per batch and five-second interval. The service bus has its own WebSocket. The exercise changes both Odoo process mode and service dispatch, so individual effects require a further controlled comparison.

## Results for 1,000 buyers in each run

All values are seconds. The four timestamps appeared in the expected order for every buyer. There was exactly one observed dispatch for every purchase in both runs.

| Interval | One connection, median | One connection, P95 | Two connections, median | Two connections, P95 |
| --- | ---: | ---: | ---: | ---: |
| Service queue, intake to dispatch | 11.702 | 13.425 | 8.661 | 8.942 |
| Dispatch to purchase commit | 0.109 | 0.197 | 0.098 | 0.113 |
| Purchase commit to branch commit | 2.911 | 3.932 | 3.803 | 4.972 |
| Intake to branch commit | 15.499 | 16.584 | 12.597 | 13.667 |

The queue P95 decreased by 4.483 seconds (33.4%). The post-commit P95 increased by 1.040 seconds. End-to-end P95 decreased by 2.917 seconds (17.6%). The maximum end-to-end time was 16.682 seconds in the first run and 13.878 seconds in the second. With the deliberate lock, the control buyer's dispatch-to-commit interval was 9.067 and 8.901 seconds respectively. The HTTP burst took 4.371 and 3.624 seconds. These are paired development configurations measured once each, including the deliberate lock and the actual burst.

The service trace measured at most one outstanding private HTTP request in the first run and two in the second. Sixteen purchase RPCs started while another request was outstanding in the second run. Each database had 1,000 distinct matched purchase visits. We paged through all 101,000 Mailpit envelopes in each run. Each of the 100,000 synthetic contacts received one initial offer. Only the expected 1,000 buyers received a receipt, exactly once each. We also checked the raw control receipt.

As a cross-check, the first half-second spool sample showing all purchases acknowledged came 18.227 seconds after burst start in the first run and 12.523 seconds in the second. Both runs peaked at 12,000 pending tracking hits. Tracking drained in 250.663 and 127.309 seconds respectively.

Both runs completed all 100,000 journeys, including 99,000 timeouts. For continuity with the preceding report, the P95 from the common deadline to the timeout visit's creation timestamp was 410.072 seconds and 322.250 seconds respectively. These timeout figures use the legacy visit metric and are separate from the buyer commit measurements above.

For the commit measurements the benchmark queried committed rows after all buyers had been routed. The fixture contained one published campaign and one journey per synthetic contact.

```sql
SELECT e.external_id,
       pg_xact_commit_timestamp(e.xmin) AS purchase_committed,
       pg_xact_commit_timestamp(v.xmin) AS branch_committed
FROM oducustomer_event e
JOIN oducustomer_journey j ON j.profile_id = e.profile_id
JOIN oducustomer_visit v ON v.journey_id = j.id
WHERE e.name = 'purchase' AND v.position = 2 AND v.outcome = 'matched';
```

[Environment configuration and verification](../../log/2026-12-09-oducustomer-20-email.md#purchase-queue-latency-and-odoo-worker-configuration)

A [paired timeout benchmark](2026-12-09-mass-timeouts.md) measures the subsequent decision batching change at the same concurrency.

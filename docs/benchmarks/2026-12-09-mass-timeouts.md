# Mass Wait Until timeouts on 100,000 contacts

On 9 December 2026 UTC, two fresh Odoo 20 databases ran the same published purchase campaign sequentially. The baseline used addon 20.0.1.41.0, the candidate used 20.0.1.42.0. Both used service image bld-0ef6bd8beccd, three Odoo HTTP workers, two service RPC connections and the existing 64-journey claim limit. The P95 time from deadline to committed timeout dropped by 53.5%.

## Timeout latency

All values are seconds, across 99,000 non-buyers in each run. Each row uses the percentile of its own individual intervals.

| Interval | Baseline P50 | Baseline P95 | Baseline P99 | Candidate P50 | Candidate P95 | Candidate P99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Deadline to claim start | 102.474 | 185.721 | 192.518 | 48.627 | 86.379 | 89.223 |
| Claim start to commit | 0.099 | 0.145 | 0.209 | 0.035 | 0.055 | 0.080 |
| Deadline to committed timeout | 102.566 | 185.890 | 192.611 | 48.665 | 86.405 | 89.249 |

The saved deadline is external to the journey. The visit's create_date is the Odoo cursor's cached PostgreSQL transaction start. Commit time comes from pg_xact_commit_timestamp on the timeout visit. The first interval measures how long the contact waited for its claim transaction to start. The second includes the decision, visit writes and other work in that transaction. The final row measures when the outcome became visible. All 99,000 timeout visits in both runs had a commit timestamp.

The earlier three-worker run recorded P95 322.250 seconds from deadline to claim start. The same metric reached 86.379 seconds in the candidate. The same-session baseline is the comparator for the percentage above. Each version ran once, so the timings include host and scheduler variation. [Earlier load report](2026-12-09-purchase-queue.md)

## Purchases during the same burst

| Interval across 1,000 buyers | Baseline P95, s | Candidate P95, s |
| --- | ---: | ---: |
| Service intake to dispatch | 10.486 | 10.23 |
| Dispatch to purchase commit | 0.112 | 0.07 |
| Purchase commit to branch commit | 3.078 | 2.38 |
| Service intake to committed branch | 12.624 | 11.581 |

The trace matched all 1,000 distinct service receipts and HTTP dispatches to their purchase and visit commits. An 11-second database lock deliberately delayed purchase writes during the burst. The candidate control purchase reached the service at 2026-12-09 19:35:31.81614 UTC, had deadline 2026-12-09 19:35:35 UTC, committed in Odoo at 2026-12-09 19:35:41.611796+00, and committed its matched branch at 2026-12-09 19:35:43.541862+00. It received one receipt in Mailpit.

## Workload and checks

The fixture seeded 100,000 synthetic profiles already waiting after their first email. The SMTP preload used the service message builder and sent the 100,000 offers to the isolated Mailpit. The service then received 10,000 opens, 2,000 clicks and 1,000 purchases over HTTP. For each run, the actual worker processed the decisions and sent the 1,000 follow-up receipts. The two decision steps each had exactly 100,000 visits from 100,000 journeys, with 1,000 purchase paths and 99,000 timeouts. The workflow summary and every per-recipient tracking count matched the fixture.

The mailbox audit paged through all 101,000 envelopes in each run and compared the exact recipient sets, including uniqueness and absence of Cc/Bcc. Three original MIME bodies had the expected tracking URLs, and the control receipt matched its subject and body. Both SMTP servers used internal Docker networks.

During SMTP preparation a separate rollback-only Odoo shell transaction profiled the same 64 non-buyers on each version. The baseline made 275 SQL calls, including 128 scalar conversion checks and 128 separate ORM visit creates across the two steps. The candidate (commit 723cbcc) made 22 SQL calls and one ORM multi-create for the 128 visits. The profiled claims took 0.271 and 0.070 seconds respectively. These profiles diagnose the claim and are separate from the end-to-end measurements.

[Environment, deployment and checks](../../log/2026-12-09-oducustomer-20-email.md#mass-wait-until-timeouts)

The [claim-size comparison](2026-12-09-wait-claim-size.md) tests an extended page of 256 expired waits against a fresh 64-row control.

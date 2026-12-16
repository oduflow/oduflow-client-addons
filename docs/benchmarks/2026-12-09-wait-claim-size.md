# Wait Until claim size on 100,000 contacts

On 9 December 2026 UTC, two fresh Odoo 20 databases ran the purchase campaign sequentially. The baseline used 20.0.1.42.0 with a fixed 64-journey claim. The candidate kept the ordinary limit of 64 and allowed up to 256 consecutive expired waits. Both used the same worker image, three Odoo HTTP workers, two service RPC connections and the same workload.

## Timeout latency

The 99,000 non-buyers shared one deadline. Values are seconds per participant. Commit timestamps cover every timeout in both runs.

| Interval | 64 P50 | 64 P95 | 64 max | 256 P50 | 256 P95 | 256 max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Deadline to committed timeout | 44.288 | 75.753 | 78.990 | 31.485 | 54.428 | 56.505 |
| Deadline to claim start | 44.258 | 75.728 | 78.958 | 31.384 | 54.333 | 56.428 |
| Claim start to commit | 0.030 | 0.039 | 0.105 | 0.099 | 0.161 | 0.469 |

The change in P95 deadline-to-commit latency was a 28.2% reduction. The baseline recorded 1547 transactions containing timeouts, including 1546 full claims of 64. The candidate recorded 387, including 386 full claims of 256. Within one minute of the shared deadline, transactions had started for 71,872 and 99,000 timeouts respectively. Each configuration ran once. Host scheduling and burst timing can vary.

The candidate trades a longer individual transaction for fewer claims. The transaction-duration P95 grew from 39 ms to 161 ms, while all 99,000 timeout decisions committed within 56.505 seconds of their common deadline. The 256-row ceiling applies only after a full head of expired waits. In a separate rollback-only check two concurrent claims obtained consecutive disjoint sets of 256 rows.

## Buyers

| Interval across 1,000 buyers | 64 P95, s | 256 P95, s |
| --- | ---: | ---: |
| Service intake to dispatch | 9.794 | 10.382 |
| Dispatch to purchase commit | 0.064 | 0.058 |
| Purchase commit to branch commit | 2.731 | 2.828 |
| Service intake to branch commit | 11.343 | 11.893 |

All 1,000 purchase dispatches matched their service receipts, committed events and committed branch visits. The synthetic purchases arrived ahead of the common timeout wave. The extended claim applies to expired waits, and the buyer measurements describe that burst. In the 256 run the control purchase arrived at 2026-12-09 21:06:04.361126 UTC. Its deadline was 2026-12-09 21:06:08 UTC, the event committed at 2026-12-09 21:06:14.353933+00, and the matched branch committed at 2026-12-09 21:06:16.843051+00. Mailpit received its receipt exactly once.

## Verification

Each database started with 100,000 parked synthetic contacts and one accepted offer per contact, preloaded by SMTP into its isolated Mailpit. The actual service processed 10,000 opens, 2,000 clicks and 1,000 purchases, including the control purchase deliberately held past its deadline in Odoo. It sent the follow-up receipts. All 100,000 journeys finished in each run, with exactly one visit per contact at each of the two decisions. The stored branch and email summary matched the expected paths and the per-recipient tracking check found zero mismatches.

For each run, the audit paged through all 101,000 Mailpit envelopes. It verified the distinct sets of 100,000 offer recipients and 1,000 receipt recipients, one message of each expected type per address, and empty Cc/Bcc. Three sampled offer bodies contained the expected tracking URLs and the control receipt matched its subject and body. Both SMTP servers were confined to disposable Docker networks.

The time from deadline to claim start uses the saved individual deadline and the transaction timestamp on the timeout visit. Claim start to commit is the full transaction duration. Deadline to commit measures when other sessions can see the decision. [Measurement method](2026-12-09-mass-timeouts.md) · [Operation journal](../../log/2026-12-09-oducustomer-20-email.md#wait-until-claim-size-comparison)

# OduCustomer email architecture

## Ownership

One audience workspace per Odoo database. Odoo owns profiles, consent, events, reusable templates, publication, segmentation and the journey ledger. Native list and form views provide editing, preview, publication and reporting. The Oduflow service oducustomer-service runs the oducustomer_service asyncio process. It owns network timeouts, SMTP concurrency and reporting transport results. Neither Odoo HTTP requests nor background Odoo jobs open campaign SMTP connections. This stack has no dependency on queue_job or Customer.io.

## Scheduling and identity

Publishing freezes the ordered content and delay rules in a JSON revision. A single insert enrolls the eligible profiles for a one-time audience. Event entry and periodic segment entry use a unique campaign/profile pair. One profile can enter a particular revision once. Separate external event IDs make retrying ingestion idempotent. Goal events exit waiting participants. Fixed or random waits persist a computed UTC deadline, including trailing waits. The worker advances up to 64 due journeys in one database transaction. A condition on a step skips that step when the specified event is absent.

## Command and result channel

After a successful scheduling transaction the Odoo bus sends a wake signal on a database-specific channel. The worker reads its channel and websocket version through an authenticated JSON-2 call and subscribes using the matching Origin. Notifications carry no email content. The ten-second fallback poll also handles due timers; membership refresh runs roughly once a minute. A delivery batch has at most 16 entries. Authorization and completion use batched JSON-2 requests. SMTP connections run concurrently with a 30-second per-message deadline. A unique database claim and row locks coordinate simultaneous instances.

## Recovery

Pending rows may be claimed. A claimed row has a five-minute lease and can safely return to pending if authorization never happened. Authorization rechecks the claimed address, global and topic consent and goal exit immediately before handing work to the transport. A service interruption after authorization leaves an uncertain SMTP outcome. On lease expiry the delivery becomes unconfirmed and its journey requires review. It is never automatically retransmitted. A late receipt with the matching claim can complete it. A preference change after network handoff cannot recall an accepted email.

## Boundaries for this release

Recipients use synthetic addresses at example.test and its subdomains. The only configured worker SMTP destination is the team's capture-only Mailpit. SMTP acceptance, counts and journey progress are available in Odoo. The service does not collect opens, clicks, bounces or inbox delivery receipts. The workflow editor uses ordered steps and event conditions. A free-form branching canvas, an ESP transport, A/B experiments, a transactional send endpoint and historical Customer.io migration are future email work. Other messaging channels are outside scope.

Authenticated event ingestion uses POST /json/2/oducustomer.event/track with profile_external_id, event_id and name. The API requires Customer Marketing permissions. The synthetic runtime uses a worker RPC key for bus_settings, refresh_segments, claim_batch, authorize_batch and finish_batch. Lease and status transitions are covered by the Odoo module tests.

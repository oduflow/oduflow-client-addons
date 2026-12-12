# Public service boundary

## Decision

Accepted on 2026-12-07 for OduCustomer on Odoo 20. The only Internet-facing application for email recipients and customer integrations is oducustomer-service. Every new public feature must define an explicit service route. The service owns public HTML, cookies, external authentication, request admission, durable queues and network I/O. Odoo owns the authoritative profile, consent history, workflow decisions, rate limits, delivery state and operator interface. Service-to-Odoo RPC and the bus use the private network. Administrators access Odoo over VPN or equivalent private access.

## Contracts

| Caller | Public surface | Completion |
| --- | --- | --- |
| Email client | GET or HEAD /oducustomer/track/{kind}/{token} | Local durable tracking and redirect catalog. |
| Recipient | GET or POST /oducustomer/preferences/{token} | Tokenized subscription, unsubscribe and topic form for an existing profile. Saving requires a browser-bound CSRF token and a private Odoo commit. |
| Integration | POST /api/v1/events or /api/v1/sends | Durable acceptance returns HTTP 202 and a receipt URL. Repeating the same ID and body returns the existing receipt. |
| Profile integration | POST /api/v1/identify | The separate `identify` scope queues a profile by `external_id` and `request_id`. Creation requires an unused synthetic email. Updates can change name and custom attributes. Consent, topics and existing email addresses remain unchanged. A reused key with different content returns HTTP 409. |
| Transactional integration | POST /api/v1/transactional | The separate `transactional` scope admits one `recipient` external ID, a published `template` key, a stable `request_id` and optional `data` object. The same receipt protocol applies. |
| Integration | GET /api/v1/receipts/{receipt} | Only the admitting integration can read queued, applied, rejected or conflicting status and result. An identification conflict found in Odoo returns HTTP 409 on lookup. |
| Synchronous client | POST /json/2/oducustomer.event/track or /json/2/oducustomer.send.request/send | Finishes the private operation before replying. The send response includes the enrollment count. These are exact service adapters. |
| Visitor | GET or POST /forms/{form_key} | Renders the published definition or queues a verification email locally. |
| Visitor | GET or POST /forms/confirm/{token} | Renders the review page or privately commits consent, attributes and campaign entry. |
| Monitoring | GET /livez | Service readiness. |

Expose only these paths. Configure the service origin independently of the Odoo web base URL. Never forward a client-selected database, model, method, backend authorization header or arbitrary private URL. Issue scoped service credentials to integrations, map each identity to its own private Odoo principal, and document key rotation. Keep the one-connection default across delivery, integration, preference and tracking traffic.

## Consent and failure behavior

GET and HEAD are read-only. Form reads reuse a short private in-process cache and coalesce concurrent misses. The service renders the form without Odoo web assets. On POST, Odoo locks the profile, compares the submitted version and records the current choices. Successful revocation precedes any later send authorization. A handoff already started can finish; the service orders confirmation against that handoff. If Odoo is unavailable, the form cannot confirm a change. Clients can retry safely. Signup forms have a separate 24-hour ownership confirmation flow on the service. Mailbox links open a review page, and the explicit confirmation POST applies the signup.

## Deployment and migration

Publish the public paths on the service hostname. Route historical token URLs on earlier hostnames directly to the same service. Distribute new integration credentials, exercise both API contracts, and verify an administrator login and bus connection over the actual VPN. Then remove Internet ingress to the Odoo UI, RPC, database manager and websocket, including alternate hostnames and ports. Test from outside the VPN and from an authorized VPN client independently. A public hostname retained for old links should route only its allowlisted email paths. An internal Docker address alone does not demonstrate administrator VPN access.

## Approved performance work

Publication and asynchronous bulk sends freeze the eligible audience at admission and materialize it in resumable pages. Direct membership checks, changed-profile processing and periodic bounded sweeps replace repeated full audience loads. A claim reports workflow progress separately from returned email jobs. The worker schedules ready journeys promptly, limits lease recovery, reuses compiled link structure, creates missing targets in batches and continues servicing other traffic during SMTP handoff. The final consent, address and frequency checks remain in Odoo. Operational follow-up is to compare oldest queue age and interactive latency under the operator’s real traffic mix before raising the connection limit.

Odoo owns form design settings. The service renders the shared header and footer on recipient pages and applies per-form overrides and field/button colors on signup and confirmation. Presentation uses the existing catalog and public routes.

Logo downloads use the existing public /forms route. Visitors fetch the cached image from the service. Only configured query parameters enter its confirmation outbox, using the same private confirmation RPC as visible answers.

A signup POST records submission statistics alongside the local grant. The existing private settings sync exports only the grant digest, form key and configured source tags. Opening the public form or resending the same active request creates no additional reporting record.

Queued event ingress reads a FIFO page bounded by 32 rows per connection. Each concurrent request uses the same integration identity and scope, and owns a disjoint set of contact identifiers. A conflicting contact or a change of identity or scope ends the wave. Send requests use one batch. The service acknowledges successful batches individually and retries failed requests from durable storage. The next wave starts after all requests in the current wave have returned.

## One-click marketing opt-out

The service accepts a form POST at `/oducustomer/preferences/unsubscribe/{token}`. The opaque delivery capability is bound to the address and consent generation. The gateway queues the operation behind pending SMTP reports and waits for a successful worker RPC. GET and HEAD cannot mutate preferences. The regular editor, signup confirmations and transactional messages do not use this one-purpose grant. There is no new Odoo public route or dependency on public Odoo access.

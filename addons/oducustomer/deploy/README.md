# Email service deployment

Build with `oducustomer_service/` as the Docker context. Run one instance for each Odoo database. Use the existing capture-only Mailpit SMTP host on port 1025. Mount the worker API key read-only and a separate persistent volume read-write at `/var/lib/oducustomer`, owned by UID/GID 65534. The image initializes this directory for new named volumes. The SQLite database, WAL and redirect targets must survive container replacement. Use SQLite’s online backup API for a consistent backup. Restore the spool together with the corresponding Odoo database and its batch receipts.

Set `ODOO_URL` to the internal Odoo origin and `ODOO_DATABASE` to the database name. Inject `ODOO_API_KEY` from the worker credential mount at startup. The key belongs to a dedicated Customer Delivery Service user. Publish the allowlisted routes in the [public service boundary](../../../specs/public-service-boundary.md) on port 8080. The health endpoint reports recent Odoo contact. Ingress for known tokens continues during an upstream outage. A full input queue or failed local write returns 503.

In OduCustomer → Email service set the public HTTPS service origin before sending any email. Administrators control the RPC limit, target count per batch and flush interval there. The bus WebSocket is separate from the bounded RPC pool. For a direct connection to prefork Odoo, set ODOO_BUS_URL to the internal evented origin (port 8072 by default). Keep ODOO_URL on the HTTP origin (normally 8069). If both use one reverse proxy, ODOO_BUS_URL defaults to ODOO_URL. The service registers all destinations locally before SMTP and also imports existing tracker tokens in pages. The catalog cursor is persisted in the spool. Keep the previous tracking hosts reachable when changing domains.

For the team 1 development stack the gateway uses the [legacy path router](oducustomer-20-legacy-tracking.yml) in its watched Traefik dynamic configuration directory. It matches the historical hostname and only the tracking, preference and two integration paths. The Docker provider’s worker tracking service handles the request directly. For other environments substitute the actual hostname, entry point and service name. An Odoo 307 redirect supports installations that have not installed the ingress rule. The service renders the public preferences form and submits changes to a private worker-only method.

On the oducustomer-20 environment, Oduflow persists ODOO_WORKERS=3 on Odoo and the Email service connection limit is 2. The [browser WebSocket route](oducustomer-20-websocket.yml) forwards the exact /websocket path to port 8072. The service connects directly over the team network. Check the HTTP login, a WebSocket subscription and service /livez after changing worker mode.

The [deployment journal](../../../log/README.md) records the active settings and image. The isolated [burst and recovery test](tests/test_tracking_service.py) uses the worker image and a local stand-in for the Odoo API. Run from the repository root with the worker image tag in WORKER_IMAGE.

```sh
docker run --rm --network none -e PYTHONPATH=/app -e TRACKING_TEST_HITS=100000 -i "$WORKER_IMAGE" python -u - < addons/oducustomer/deploy/tests/test_tracking_service.py
```

For split Wait Until cutoffs, upgrade the Odoo addon to 20.0.1.39.0 before replacing the worker image. Check the existing tracking volume and /livez after replacement. During rollback, restore the previous worker image before reverting Odoo. The old worker sends the combined cutoff.

## Integration credentials

Mount a read-only JSON object at `/run/worker/integrations.json` or set `INTEGRATION_CONFIG` to its path. Each key is a stable integration identity. Its value has `scopes` (an array containing `events`, `sends`, `transactional` or `identify`), `sha256` (lowercase SHA-256 of a separately generated random public bearer), and `odoo_key` (a private expiring RPC key). The private principal needs Customer Service Ingress and the matching Customer Marketing, Customer Email API Sender or Customer Profile API Writer group. Use separate identities for separate clients. Give clients only their public bearer. Create the file with mode 0600 for the worker UID. Replace it atomically, restart the service and revoke superseded backend keys after checking a receipt. Keep the identity unchanged during rotation so queued jobs can finish and old receipts remain readable.

For profile updates, upgrade Odoo before replacing the worker and exposing `POST /api/v1/identify` on the service hostname. Keep this scope disabled by default. Give each trusted profile source its own `identify` bearer and Odoo user with Customer Service Ingress and Customer Profile API Writer. Keep the same user ID across key rotations. Check a synthetic profile and its receipt, then repeat the request with changed content to verify HTTP 409. Back up the spool and Odoo together. Both retain request keys and hashes beyond the seven-day receipt window. Use opaque request keys without personal data. Stop producers and drain requests before removing the scope and restoring the previous worker and addon.

For single-recipient messages, upgrade Odoo before replacing the worker and exposing `POST /api/v1/transactional` on the service hostname. Grant the public identity the `transactional` scope and its private principal Customer Service Ingress and Customer Email API Sender. The queue and receipt route are shared. Verify a published test key with a subscribed synthetic profile and check Mailpit. To roll back, stop producers, drain pending receipts, remove the scope and restore the earlier worker before reverting Odoo.

The queue accepts JSON requests up to 64 KiB, holds up to 10,000 pending commands and rejects additional new commands with HTTP 503. Completed receipts older than seven days are pruned on later completions. A retry of the same key with changed content returns 409. Clients check the receipt until applied or rejected. For the synchronous adapters, migrate existing callers to the issued service bearer. A private Odoo credential stays on the server.

Keep the backend hostname and bus private. Verify a VPN login before removing the development Odoo web route. Keep historical token paths on the public gateway and forward only those routes and the two exact compatibility methods. The example is a legacy path override; the environment’s general Odoo frontend requires its own access policy.

For the team 1 public gateway, the [cutover configuration](oducustomer-20-public-cutover.yml) preserves the historical email routes and sends other requests for the historical hostname to an unregistered service path (404). Install it only on the Internet-facing entry point after testing the administrator’s separate VPN origin. Keep the receiver's actual Docker backend and rule priorities in sync with the environment. Removing this override restores the prior development frontend. Restrict other hostnames, raw ports and alternate ingress separately.

For workflow diagnostics, upgrade the Odoo module before deploying a worker that sends trace acknowledgements in claim_batch. To roll that feature back, restore the previous worker first. No additional port, credential, service or persistent worker volume is required. The Odoo and worker logs both use the OC_TRACE marker. See the [admin guide](../doc/admin_guide.md) for a filter by journey ID and the [deployment journal](../../../log/README.md) for the tested image.

For workflow diagram snapshots, upgrade the Odoo module to 20.0.1.5.0 or later before updating the service image. Open a published diagram and check its calculation time advances while it is visible. The service uses the existing worker credential, connection limit and spool configuration. To roll back, restore the previous worker image before reverting the module.

For event-bound email fields, deploy the worker that handles event_values and upgrade the module to 20.0.1.9.0. Publish templates using event fields after both components are active. Verify a synthetic event campaign in Mailpit with two event IDs and different order numbers.

For confirmed signup, upgrade OduCustomer to 20.0.1.19.0 before replacing the worker image. Add /forms on port 8080 to the service hostname alongside the existing routes. Keep the existing SQLite volume for pending confirmation emails and grants. Verify service readiness, publication, the confirmation and the campaign email with Mailpit. For rollback, unpublish forms before reverting the image and routes.

For form design, upgrade the module to 20.0.1.20.0 and update the worker image. Header, footer and color metadata travel in the existing catalog. A rollback to the previous worker restores its default layout while preserving signup grants.

The shared form logo is distributed on the private catalog refresh. The existing public /forms route covers /forms/assets/logo/{digest}. Cold workers fetch the image once, verify its digest and serve subsequent image requests from memory.

The worker keeps signup submission statistics in the existing SQLite volume until the private settings sync acknowledges them. Deploy the Odoo module upgrade before starting the updated worker. The public route set stays the same.

For SMTP refusal diagnostics, upgrade oducustomer to 20.0.1.52.0 or later before applying the new worker image. The updated addon accepts receipts from the previous worker. On rollback restore the preceding worker before reverting the addon.

For 20.0.1.63.0, upgrade the addon before starting the matching service image. Verify the worker can call refresh_audience with its existing private credential. Check Data Index refresh time and a segment count. Enable transactional access only on explicitly selected integration identities. The default marketing limits are disabled. Keep Mailpit as the only SMTP target. Before reverting, pause new requests, reconcile queued receipts and deferred deliveries, and retain the spool. Restore the matching service and addon revisions together. See the [deployment journal](../../../log/README.md).

### Upgrade to 20.0.1.64.0

Apply the module first. Build the image from this directory and preserve the existing tracking volume, worker RPC key mount and concurrency limit. The service migrates the local signup store on startup. Include the new translation, identify validation and unsubscribe helpers in the build. Existing public prefixes cover translated forms and marketing unsubscribe POSTs. If routing is restricted to individual endpoints, route the unsubscribe path and any enabled profile ingress to the service on 8080. No new public Odoo routes are required.

Keep integrations disabled until provisioned. The optional profile writer uses its own private account and scope. No SMTP provider credentials or DKIM keys are part of the Mailpit setup. Before a rollback preserve both databases and drain the spool. A prior image cannot process new identify jobs. Consult the [deployment journal](../../../log/README.md) for the applied revision and test evidence.

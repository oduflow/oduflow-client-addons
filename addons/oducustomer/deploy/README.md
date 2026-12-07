# Email service deployment

Build with `oducustomer_service/` as the Docker context. Run one instance for each Odoo database. Use the existing capture-only Mailpit SMTP host on port 1025. Mount the worker API key read-only and a separate persistent volume read-write at `/var/lib/oducustomer`, owned by UID/GID 65534. The image initializes this directory for new named volumes. The SQLite database, WAL and redirect targets must survive container replacement. Use SQLite’s online backup API for a consistent backup. Restore the spool together with the corresponding Odoo database and its batch receipts.

Set `ODOO_URL` to the internal Odoo origin and `ODOO_DATABASE` to the database name. Inject `ODOO_API_KEY` from the worker credential mount at startup. The key belongs to a dedicated Customer Delivery Service user. Expose `/oducustomer/track/` and `/livez` on port 8080. The health endpoint reports recent Odoo contact. Ingress for known tokens continues during an upstream outage. A full input queue or failed local write returns 503.

In OduCustomer → Email service set the public HTTPS tracking origin before sending tracked messages. Administrators control the RPC limit, target count per batch and flush interval there. The bus WebSocket is separate from the bounded RPC pool. The service registers all destinations locally before SMTP and also imports existing tracker tokens in pages. The catalog cursor is persisted in the spool. Keep the previous tracking hosts reachable when changing domains.

For the team 1 development stack the gateway uses the [legacy path router](oducustomer-20-legacy-tracking.yml) in its watched Traefik dynamic configuration directory. It matches only the Odoo hostname and tracking prefix. The Docker provider’s worker tracking service handles the request directly. For other environments substitute the actual hostname, entry point and service name. An Odoo 307 redirect supports installations that have not installed the ingress rule. The public preferences form stays on Odoo.

The [deployment journal](../../../log/README.md) records the active settings and image. The isolated [burst and recovery test](tests/test_tracking_service.py) uses the worker image and a local stand-in for the Odoo API. Run from the repository root with the worker image tag in WORKER_IMAGE.

```sh
docker run --rm --network none -e PYTHONPATH=/app -e TRACKING_TEST_HITS=100000 -i "$WORKER_IMAGE" python -u - < addons/oducustomer/deploy/tests/test_tracking_service.py
```

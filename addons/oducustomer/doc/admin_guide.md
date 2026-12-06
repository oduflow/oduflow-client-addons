# Email administration

Install the addon on Odoo 20. Assign Customer Marketing to operators. Give the separate service account Customer Delivery Service and issue a scoped, expiring RPC key. Set the public base URL and freeze it so preference links resolve correctly. The worker reads its key from the mounted credential at startup. Rotate it by replacing the file, restarting the service and revoking the old key.

Configure the isolated outgoing mail server to use Mailpit on port 1025. Build and start the async worker as described in the [deployment overview](../deploy/README.md). Check its readiness and compare captured messages with the Odoo delivery log. Investigate uncertain deliveries before taking any manual action. Restrict mailbox access to the team network.

## Email send API

Assign Customer Email API Sender to a dedicated integration account. Use its expiring RPC key with the JSON-2 endpoint `/json/2/oducustomer.send.request/send`. Supply `campaign_id`, a unique `request_key` and optionally `profile_external_id`. Omit the profile to enroll the published campaign's eligible audience. Reuse the same key and payload on retry. The response contains the original enrollment count and request ID.

Keep the public base URL reachable by email clients for tracking. Public tracking routes use opaque tokens and redirect only to destinations stored when preparing an email. Only static absolute HTTP and HTTPS links are rewritten. Preference links are independent of tracking.

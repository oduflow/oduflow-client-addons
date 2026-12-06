# Email administration

Install the addon on Odoo 20. Assign Customer Marketing to operators. Give the separate service account Customer Delivery Service and issue a scoped, expiring RPC key. Set the public base URL and freeze it so preference links resolve correctly. The worker reads its key from the mounted credential at startup. Rotate it by replacing the file, restarting the service and revoking the old key.

Configure the isolated outgoing mail server to use Mailpit on port 1025. Build and start the async worker as described in the [deployment overview](../deploy/README.md). Check its readiness and compare captured messages with the Odoo delivery log. Investigate uncertain deliveries before taking any manual action. Restrict mailbox access to the team network.

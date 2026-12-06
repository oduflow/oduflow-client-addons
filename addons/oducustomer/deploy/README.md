# Email stack

Build the service with oducustomer_service as the Docker build context. Supply ODOO_URL, ODOO_DATABASE and ODOO_API_KEY for a dedicated user with the Customer Delivery Service group. Keep the key in team secret storage. Mount no volumes. Connect to Odoo on the team network. Configure the Odoo outgoing server to use oduflow-1-svc-oducustomer-mailpit on port 1025 with no authentication or encryption in the isolated test environment. The async service uses that same capture-only SMTP host. Expose only Mailpit /livez on its web port 8025.

See the [deployment journal](../../../log/README.md).

# Email development

Open OduCustomer in the Odoo 20 test workspace. The sample campaign Oduflow · welcome series shows email and wait cards, deliveries and current participant deadlines. The first test mailbox contains only synthetic data.

## Acceptance checks

1. Create a synthetic subscribed profile and a manual or dynamic segment. Preview the audience.
2. Create an email template and insert {{name}} in the subject and body. Select a preview profile and choose Send to Mailpit.
3. Build a campaign with two emails and four waits. Include a random wait of 1–600 minutes and a long wait of 1,438,560 minutes. Compare persisted UTC deadlines before and after restarting the service. Use zero-minute waits for quick end-to-end testing.
4. Use the internal Mailpit API to verify the envelope and personalized content. Open the preference link from a captured message and turn off email. Verify consent history and the subsequent dispatch decision.
5. Exercise delayed work, repeated events, worker-only authorization and abandoned claims with run_odoo_tests on Oduflow. Use synthetic load fixtures in a rolled-back transaction. Check campaign, profile, template, segment and delivery forms using agent-browser and close it after testing.

See the [technical contract](../specs/email-runtime.md), [deployment overview](../addons/oducustomer/deploy/README.md) and [operational record](../log/2026-12-06-oducustomer-20-email.md).

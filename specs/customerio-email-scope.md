# Email feature map

The reference workspace review on 2026-12-06 included People, Segments, Data index, Automations, Broadcasts, Transactional, Message library, Design Studio, Reports, activity logs and workspace settings. It included an existing automation and its published workflow, the audience builder and a populated message editor. No source workspace data is imported.

| Reference workflow | OduCustomer implementation | Boundary |
| --- | --- | --- |
| Identify a person and review activity | Profile, external identifier, optional contact link, named events and consent history | One workspace per database. |
| Define an audience | Manual membership, email suffix, event and additional domain conditions with audience preview | Only supported profile fields are available to runtime evaluation. |
| One-time broadcast | Schedule a current-audience campaign with one email | The initial enrollment is a snapshot. Later opt-outs still apply. |
| Automation | Published ordered revision, event or segment entry, fixed or random waits, conditional steps, exit event | One enrollment per profile and campaign. |
| Write and test content | HTML editor, reusable template, name personalization, preview and synthetic test delivery | The initial editor uses Odoo's HTML field. |
| Inspect results | Participant deadlines, message states, SMTP acceptance counts and Mailpit captures | Acceptance is the observable transport outcome on this stack. |
| Subscription center | Global consent, topic selection, tokenized public preferences and history | Change requests are POSTs protected by CSRF. |
| Transactional API, experiments, reports and design components | Subsequent email roadmap | Require separate acceptance criteria and provider integration before production. |

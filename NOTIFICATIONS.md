# Incident notifications

Notifications are disabled until an administrator creates and enables a rule. Configure destinations in the API environment. Example values below are placeholders and must be replaced with secrets in a protected environment.

```sh
NOTIFICATION_DESTINATIONS='{"ops_mail":"ops@example.com","ops_hook":"https://hooks.example.com/private-path","ops_slack":"https://hooks.example.com/slack-path"}'
NOTIFICATION_ALLOWED_HOSTS=hooks.example.com
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_FROM=tracemesh@example.com
SMTP_USERNAME=tracemesh
# SMTP_PASSWORD is supplied by the secret manager
DASHBOARD_URL=https://monitor.example.com
```

Email uses SMTP STARTTLS with certificate verification. Generic webhooks receive a JSON incident event. Slack-compatible webhooks receive a text payload containing the event. Webhook URLs must use HTTPS, have an approved hostname and contain no query or fragment. Destination values stay server-side; the UI and API expose aliases only. Use distinct aliases for channels as appropriate. No real external destinations are contacted by automated tests.

Events include detection, an increase in observed severity, a changed nonempty root cause, and resolution. Payloads include incident ID, cluster, namespace, probable cause, affected workloads, severity, evidence summary, timestamp and an optional dashboard link. A per-rule event cooldown defaults to 300 seconds and is configurable from 30 to 86400 seconds. Repeated observations do not create new events. A rule must be enabled when the event is observed.

PostgreSQL stores the delivery queue and history. A separate worker retries at most three times with 30- and 60-second delays. Delivery errors do not interrupt monitoring. A crash after a provider accepts a message but before the database commit may produce a duplicate; consumers should deduplicate using incident ID and event information. Disabled or removed rules stop pending deliveries. Inspect GET /notifications/deliveries for status. Secrets and provider error bodies are not recorded.

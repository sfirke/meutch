# Meutch Deployment Guide

This document provides deployment instructions for Meutch. Mostly written for the flagship instance at [https://www.meutch.com](https://www.meutch.com), but applicable to anyone else deploying their own instance.

## Environment Configuration

### Required Environment Variables

All deployments require these core variables:

```bash
# Flask
SECRET_KEY=<generate-with-secrets.token_hex(32)>
FLASK_APP=app.py
FLASK_ENV=production  # or 'staging' for staging environment

# Database
DATABASE_URL=postgresql://user:password@host:port/database

# Storage Backend
STORAGE_BACKEND=digitalocean  # or 'local' for file system storage

# URL Building (Required for CLI and scheduled jobs, i.e., overdue email reminders)
# IMPORTANT: Include the scheme (http:// or https://) in SERVER_NAME
# Use http://localhost:5000 for local development
SERVER_NAME=https://your-domain.com  # e.g., https://meutch.com
```

### Optional: DigitalOcean Spaces (if STORAGE_BACKEND=digitalocean)

```bash
DO_SPACES_REGION=nyc3
DO_SPACES_KEY=<your-spaces-key>
DO_SPACES_SECRET=<your-spaces-secret>
DO_SPACES_BUCKET=<your-bucket-name>
```

### Optional: Email (Mailgun)

```bash
MAILGUN_API_KEY=<your-mailgun-api-key>
MAILGUN_DOMAIN=<your-mailgun-domain>
MAILGUN_WEBHOOK_SIGNING_KEY=<your-mailgun-webhook-signing-key>

# Only needed when sharing a single Mailgun domain across environments
# (e.g. both staging and prod use replies@meutch.com).
# Set to "staging-" on staging so Mailgun routes can distinguish.
MAILGUN_REPLY_PREFIX=staging-
```

For reply-by-email, configure a Mailgun inbound route that forwards parsed messages to:

```text
https://your-domain.com/webhooks/mailgun/messages
```

**Multi-environment setup with a single Mailgun domain:** Use `MAILGUN_REPLY_PREFIX`
to encode the environment in the reply-to local part:

- Production: `reply+{uuid}@meutch.com` (no prefix)
- Staging:   `reply+staging-{uuid}@meutch.com`

Create two Mailgun routes on the same domain (routes are free):

1. `match_recipient("reply\+staging-.*@meutch.com")` → forward to `https://staging.meutch.com/webhooks/mailgun/messages`
2. `match_recipient("reply\+.*@meutch.com")` → forward to `https://meutch.com/webhooks/mailgun/messages`

Route order matters — put the more specific `staging-` rule first.

### Optional: Mobile API JWT Auth

The web app still uses Flask-Login sessions. These variables configure the parallel JWT auth surface under `/api/v1/auth` for mobile clients.

```bash
# Recommended: separate signing secret for API JWTs
JWT_SECRET_KEY=<generate-with-secrets.token_hex(32)>

# Token lifetimes
JWT_ACCESS_TOKEN_EXPIRES_MINUTES=15
JWT_REFRESH_TOKEN_EXPIRES_DAYS=30
```

Operational notes:
- Access tokens are sent as `Authorization: Bearer <token>` headers and should stay short-lived.
- Refresh tokens rotate on every successful `POST /api/v1/auth/refresh` call. Clients must replace the stored refresh token with the newly returned one each time.
- `POST /api/v1/auth/logout` revokes the whole current token family (session). Reusing an already-rotated refresh token also revokes that family and forces the user to log in again.
- If `JWT_SECRET_KEY` is unset, the app falls back to `SECRET_KEY`, but production deployments should set a dedicated JWT secret explicitly.

### Optional: Impact Estimates (item-appraiser)

Used only by the scheduled appraisal job, not by the web app. Set the key for the provider named in `IMPACT_APPRAISER_PROVIDER`.

```bash
# "claude" (default) or "deepseek"
IMPACT_APPRAISER_PROVIDER=claude
ANTHROPIC_API_KEY=<your-anthropic-api-key>
DEEPSEEK_API_KEY=<your-deepseek-api-key>

# Optional model override; unset uses the item-appraiser library default
IMPACT_APPRAISER_MODEL=
```

### Optional: API Rollout Controls And Rate Limiting

These variables harden the `/api/v1` surface for mobile clients and give deploys an operational rollback path without removing routes from the codebase.

```bash
# Emergency kill switch for the whole versioned API surface.
# When false, /api/v1/health still answers 200 with status=disabled.
API_V1_ENABLED=true

# Emergency read-only mode for non-auth mutations.
# When false, GETs plus /api/v1/auth/* remain available and other writes return 503.
API_V1_WRITE_ENABLED=true

# API-specific limiter toggle.
API_V1_RATE_LIMITS_ENABLED=true

# Strongly recommended for production and staging when using multiple workers or instances.
RATELIMIT_STORAGE_URI=redis://redis:6379/0

# Maximum size in bytes of an API request body that is not a file upload (default 1 MB).
# A tighter ceiling than the app-wide MAX_CONTENT_LENGTH below, for bodies that have no
# reason to be large. Upload endpoints are exempt so photos still go through; they are
# bounded by the per-file limit in app/utils/storage.py.
API_V1_MAX_CONTENT_LENGTH=1048576

# Default endpoint-family limits.
API_V1_AUTH_LOGIN_RATE_LIMIT=10 per minute
API_V1_AUTH_REGISTER_RATE_LIMIT=5 per hour
API_V1_AUTH_RECOVERY_RATE_LIMIT=5 per hour
API_V1_AUTH_SESSION_RATE_LIMIT=60 per minute
API_V1_WRITE_RATE_LIMIT=30 per minute
API_V1_IMAGE_WRITE_RATE_LIMIT=10 per minute
API_V1_READ_RATE_LIMIT=60 per minute
```

Operational notes:
- API responses include `X-Request-ID`, `X-API-Version: v1`, and security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`). If a client sends its own `X-Request-ID`, the API echoes it back so application logs and client-side error reports can be correlated.
- `/api/v1/health` reports `ok`, `read_only`, or `disabled` so deploy checks can distinguish normal traffic, emergency read-only mode, and a full API shutdown.
- `memory://` limiter storage is process-local. It is acceptable for local development and isolated test runs, but it will not enforce a shared bucket across multiple Gunicorn workers or multiple app instances.
- Use Redis-backed limiter storage whenever staging or production can run more than one worker or instance.

### Optional: Request Body Size Ceiling

```bash
# Largest request body the app will read, in bytes (default 128 MB).
MAX_CONTENT_LENGTH=134217728
```

Werkzeug enforces this while reading the request stream, so it bounds the body whether or not the client declares an honest `Content-Length`. Gunicorn advertises `wsgi.input_terminated`, which means a chunked request that declares no length is otherwise handed an unbounded stream and can occupy a worker indefinitely.

This is a backstop against runaway bodies rather than a per-upload quota. It sits above the 100 MB per-file limit in `app/utils/storage.py`, so a single max-size photo still uploads, but below `MAX_ITEM_IMAGE_COUNT` files at that size (8 x 100 MB). A normal batch of phone photos is well under 128 MB, but a batch of unusually large ones is rejected with a `413`. Raise this value if that becomes a problem in practice, and cap total body size at the reverse proxy as well (for example nginx `client_max_body_size`) if your deployment has one.
### Optional: Log Level

```bash
# Threshold for every logger in the app. Default: INFO (DEBUG in development).
# Accepts a level name (DEBUG, INFO, WARNING, ERROR, CRITICAL) or a numeric level.
LOG_LEVEL=INFO
```

Logs go to stdout, where the platform's log viewer picks them up. One handler on the root logger covers `app.logger` and every module logger, so a single setting controls the lot.

Turn this up to `DEBUG` while triaging an incident and back to `INFO` afterwards — it takes effect on restart, with no code deploy. An unrecognized value falls back to the default rather than stopping the app from booting.

`INFO` is the useful production setting: the app's `logger.info` calls record what a user did just before whatever went wrong. Third-party libraries that are unreadable at low levels (`boto3`, `botocore`, `s3transfer`, `urllib3`, `PIL`) are pinned to `WARNING` regardless, so turning this up does not bury the app's own lines.

### Optional: Reverse Proxy Trust

```bash
# Number of proxy hops in front of the app whose X-Forwarded-* headers are trusted.
# Default: 1, which is correct for DigitalOcean App Platform.
TRUSTED_PROXY_COUNT=1
```

The app sits behind a load balancer, so the address it sees on the socket is the proxy, not the visitor. `TRUSTED_PROXY_COUNT` tells the app how many hops to skip from the **right-hand end** of `X-Forwarded-For` to find the real client. The rate limiter keys on that address, so getting it wrong in either direction matters:

- **Too low (or 0 behind a proxy):** every request looks like it came from the load balancer, so all clients share a single rate-limit bucket.
- **Too high:** the app trusts an address the proxy did not append — that is, one the caller supplied — so a client can claim any IP it likes.

Set this to `2` if another proxy (Cloudflare, an nginx front end) is added ahead of the platform load balancer, and to `0` when the app is exposed directly with nothing in front of it.

Before changing it, confirm the real hop count rather than guessing: log the raw `X-Forwarded-For` header on staging for a day and count the addresses.

### Optional: Opening Share Links In The Mobile App

```bash
# Apple team ID, a dot, then the bundle ID.
IOS_APP_ID=XXXXXXXXXX.com.meutch.app
# SHA-256 fingerprints of the Android signing certificates, comma-separated.
ANDROID_CERT_FINGERPRINTS=AA:BB:...
```

With these set, a phone that has the app opens `/share/...` links in it instead of the browser. The site serves them at `/.well-known/apple-app-site-association` and `/.well-known/assetlinks.json`, which return 404 while unset. Neither value is secret.

- `IOS_APP_ID`: in the mobile repo, `eas credentials` shows the Apple team ID.
- `ANDROID_CERT_FINGERPRINTS`: use the app signing key's SHA-256 from Play Console's app signing page. Google re-signs Play installs, so the upload key shown by `eas credentials` won't match them. Add that one too only if you install builds directly from EAS.

### Optional: Deployed Commit

```bash
# Shown under the heading on the admin panel.
GIT_COMMIT_SHA=${_self.COMMIT_HASH}
```

On DigitalOcean App Platform, add this to the web service component's environment
variables (Settings, then the component, then Environment Variables) with run-time scope.
`_self` means "this component", so it is rejected as an app-level variable. If it is
unset, the admin panel says the deployed commit is unknown.

The admin panel also shows when the server process started, which is usually the last
deploy but also changes when the platform restarts the container.

### Optional: Activity Log

```bash
# Turn the first-party activity log off without a code deploy. Default: true.
ACTIVITY_LOG_ENABLED=true

# How long an entry is kept, in days. Default: 90.
ACTIVITY_LOG_RETENTION_DAYS=90
```

Our own record of things that happen on the site, kept in the `activity_log` table.
Admins browse it at `/admin/activity`. Entries are written on their own database
connection, so a logging failure cannot break the request that triggered it; failures
are logged at `WARNING`.

`ACTIVITY_LOG_ENABLED=false` stops all writes. The page keeps working and shows
whatever is already there.

`ACTIVITY_LOG_RETENTION_DAYS` **does not delete anything by itself** — a scheduled prune
job enforces it. The table holds IP addresses, so that job is not optional in the long
run. Until it exists the Activity page shows a warning once the oldest entry is more than
ten days past the window.

### Optional: API Maintenance

```bash
# Purge token blocklist entries whose tokens have expired.
# Default cutoff: entries older than 7 days past their token expiry.
flask api cleanup-expired-tokens --older-than-days 7
```

Schedule this command as a periodic cron job (e.g. daily) to prevent unbounded growth of the `api_token_blocklist` table.

### Optional: Digest Scheduler Timezone

Digest cadence boundaries are evaluated in one app timezone. The scheduler now prefers `TZ` (same timezone setting used by the server/runtime), then falls back to `DIGEST_TIMEZONE`, then UTC.

```bash
# Preferred: server/runtime timezone
TZ=America/New_York

# Backward-compatible fallback (used when TZ is missing/invalid)
DIGEST_TIMEZONE=America/New_York
```

### Optional: Email Allowlist (Staging/Testing)

To prevent staging environments from sending emails to real users, configure an allowlist:

```bash
# Comma-separated list of allowed email addresses
EMAIL_ALLOWLIST=test1@example.com,test2@example.com
```

When `EMAIL_ALLOWLIST` is set, only listed addresses will receive emails. All other email attempts are logged but blocked. This allows for selected testing while not spamming users with duplicated overdue notices, etc. that are already being sent from the production environment.

**Important:** Leave `EMAIL_ALLOWLIST` unset or empty in production to send emails to all users.

The allowlist also limits push notifications.

### Optional: Push Notifications

The mobile app gets push notifications through [Expo's push service](https://docs.expo.dev/push-notifications/overview/). They are off unless this is set, on both the web service and the loan reminder job:

```bash
# An Expo access token for the account that owns the app. Keep it secret.
EXPO_ACCESS_TOKEN=<your-expo-access-token>
```

- Turn on enhanced push security for the Expo project, so that notifications can't be sent without the token.
- Staging runs on a copy of production, including members' devices, so there push stays off unless `EMAIL_ALLOWLIST` is also set. Set `FLASK_ENV=staging` and `EMAIL_ALLOWLIST` at the app level so scheduled jobs get them too; jobs don't run `startup-staging.sh`.
- Schedule `flask push check-receipts` hourly, with `DATABASE_URL`, `SECRET_KEY`, `JWT_SECRET_KEY` and `EXPO_ACCESS_TOKEN`. It removes devices that no longer have the app.

## Loan Reminder + Digest Job

Meutch includes one daily scheduled CLI job (`flask check-loan-reminders`) that now processes:

1. Loan reminder emails and push notifications
2. Digest emails

Loan reminder behavior:
- **3-day reminder**: Sent when a loan is 3 days from due
- **Due date reminder**: Sent to borrower and owner on the due date
- **Overdue reminders**: Sent on days 1, 3, 7, and 14 after the due date

Digest cadence behavior:
- **daily** users: evaluated every day (including Sunday)
- **weekly** users: evaluated on Sunday only
- **none** users: skipped
- **Idempotency**: `digest_last_sent_at` is checked against cadence period boundary in resolved scheduler timezone (`TZ` first, then `DIGEST_TIMEZONE`, then UTC) and updated only after successful send
- **Fault isolation**: one user send failure does not abort the rest of the run


### Running Manually

To test or manually trigger the reminder system:

```bash
flask check-loan-reminders
```

This runs loan reminders and digest sends in the same execution flow.

### One-Time Event Backfill

After deploying the impact ledger, create events for loans and giveaways that completed earlier. Run the dry run first, then the real run. Both are safe to repeat; the second run creates nothing.

```bash
flask impact backfill-events --dry-run
flask impact backfill-events
```

Events for items without an estimate yet are filled by `flask impact appraise` once the item is appraised.

### Automated Scheduling

#### DigitalOcean App Platform

Configure a scheduled job in your app spec:

```yaml
jobs:
  - name: loan-reminders-and-digests
    kind: SCHEDULED
    run_command: flask check-loan-reminders
    schedule: "0 9 * * *"  # Daily at 9 AM
    time_zone: America/New_York
    envs:
      - key: DATABASE_URL
        scope: RUN_TIME
      - key: SECRET_KEY
        scope: RUN_TIME
      - key: MAILGUN_API_KEY
        scope: RUN_TIME
      - key: MAILGUN_DOMAIN
        scope: RUN_TIME
      - key: EXPO_ACCESS_TOKEN  # only if push notifications are on
        scope: RUN_TIME
      - key: SERVER_NAME
        scope: RUN_TIME
      - key: TZ
        scope: RUN_TIME
      - key: DIGEST_TIMEZONE
        scope: RUN_TIME
```

Ensure all required environment variables are set in your DigitalOcean app configuration.

## Impact Estimate Appraisal Job

Item value and CO2 estimates are produced by a scheduled CLI job (`flask impact appraise`), never during a web request. Each run appraises items that have no estimate yet or whose name, description, category or photos changed since the last one, oldest first, and commits after every item so a failure partway through keeps earlier work. An item that fails is logged and retried on the next run.

The job needs the variables in [Optional: Impact Estimates (item-appraiser)](#optional-impact-estimates-item-appraiser) in addition to `DATABASE_URL` and `SECRET_KEY`.

```bash
flask impact appraise              # up to 200 items
flask impact appraise --limit 50   # cap the items appraised in this run
flask impact appraise --dry-run    # count items and estimate cost; no API calls
```

### One-Time Backfill

After the first deploy every existing item needs an estimate:

1. Run `flask impact appraise --dry-run --limit 5000` and check the item count and estimated cost.
2. Run `flask impact appraise --limit 5000` once (raise `--limit` to cover the dry-run count). It can take a while, since each item takes several seconds.
3. Run the dry run again; it should report 0 items. Anything that failed is picked up by the hourly job.

Don't let two runs overlap: if both appraise the same item, the second fails on the unique `item_id` and stops (the next run picks up the rest). Start the backfill a few minutes after the hour, or add the scheduled job once the backfill is done.

### After Upgrading item-appraiser

A new prompt or model changes every item's fingerprint, so every item needs appraising again. Follow the same steps as the one-time backfill. In the same run, impact events whose item now has an estimate from a different model or prompt are re-priced, valued as of the day each event happened. Events for deleted items keep their old value.

A release that only changes how values or CO2 are calculated, with the same prompt and model, leaves every fingerprint alone, so `flask impact appraise` re-prices nothing. Re-price past events from the inputs stored on each one instead. This also covers events for deleted items. Run it after any upgrade, after the appraise run if there is one; it only touches events valued under a different version from the one installed, so it's safe to repeat. An event whose stored inputs can't be read is logged and skipped.

```bash
flask impact reprice-events --dry-run
flask impact reprice-events
```

### Automated Scheduling

Set this up like the loan reminder job: a scheduled job in the same app, built from the same source. Only the provider settings are new.

```yaml
jobs:
  - name: impact-appraisals
    kind: SCHEDULED
    run_command: flask impact appraise
    schedule: "0 * * * *"  # Hourly; UTC is fine
    envs:
      - key: DATABASE_URL
        scope: RUN_TIME
      - key: SECRET_KEY
        scope: RUN_TIME
      - key: IMPACT_APPRAISER_PROVIDER
        value: claude
        scope: RUN_TIME
      - key: ANTHROPIC_API_KEY
        type: SECRET
        value: <your-anthropic-api-key>
        scope: RUN_TIME
```

- Put the API key on this job only, as an encrypted secret. The web app never calls the provider.
- For DeepSeek, set `IMPACT_APPRAISER_PROVIDER=deepseek` and a `DEEPSEEK_API_KEY` secret instead. Set `IMPACT_APPRAISER_MODEL` only to override the library default.
- Runs with no new or edited items make no API calls. At the default `--limit 200`, a full run takes roughly 10 minutes.
- Each run prints `Appraised`, `Failed` and `Up to date (skipped)` counts; failures are logged as `Appraisal failed for item <id>`.

## Database Migrations

After deploying new code, always run migrations:

```bash
flask db upgrade
```

## Security Considerations

1. **SECRET_KEY**: Generate a cryptographically secure key. Never commit it to version control.
   ```bash
   python -c 'import secrets; print(secrets.token_hex(32))'
   ```

2. **Database**: Use strong passwords and restrict access to trusted IPs.

3. **HTTPS**: Always use HTTPS in production (set `SERVER_NAME=https://...`).

4. **Environment Variables**: Store sensitive values in your platform's secret management system, not in plain text files.
5. **JWT Secrets**: Rotate `JWT_SECRET_KEY` with the same care as `SECRET_KEY`. Changing it invalidates all outstanding API tokens immediately.
6. **API Rollout Flags**: Treat `API_V1_ENABLED`, `API_V1_WRITE_ENABLED`, and `API_V1_RATE_LIMITS_ENABLED` as operational controls; document any temporary override used during an incident and restore the defaults after the event.
7. **Limiter Storage**: Use a shared backend such as Redis for production or staging deployments with multiple workers or instances. In-memory limiter storage is not sufficient for that topology.
8. **Request Body Size**: `MAX_CONTENT_LENGTH` defaults to 128 MB, so the ceiling applies whether or not you set the variable — no action is needed to be protected. What matters is not raising it past what your uploads actually need: it is the only bound on a chunked request that declares no `Content-Length`, so a large value there lets one request occupy a worker for as long as it keeps sending. A reverse-proxy body cap tightens the ceiling further if your deployment has one.

## Additional Resources

- [Flask Deployment Documentation](https://flask.palletsprojects.com/en/latest/deploying/)
- [DigitalOcean App Platform Documentation](https://docs.digitalocean.com/products/app-platform/)
- [Mailgun Documentation](https://documentation.mailgun.com/)

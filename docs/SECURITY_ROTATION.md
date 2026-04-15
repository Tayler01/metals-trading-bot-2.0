# Security Rotation Runbook

## What Was Removed From Git

Tracked deploy scripts no longer embed live credentials. They now require deploy-time
environment variables instead.

Affected files:
- `bot/deploy/metals_sil_prod_deploy.sh`
- `bot/deploy/metals_mgc_prod_deploy.sh`
- `bot/deploy/metals_override_deploy.sh`

## Rewrite Status

- Local history was rewritten on April 15, 2026.
- `origin/main` was force-pushed to replace the leaked root commit with a clean root commit.
- Anyone with an older clone should re-clone or hard-reset to the new `origin/main`.

## Secrets That Must Be Rotated

Rotate these immediately in the upstream services because they were committed to Git:
- Databento API key
- Webull app key
- Webull app secret
- Webull account access token
- Discord webhooks for SIL, MGC, and override alerts

Treat the exposed Webull account ID as operationally sensitive and replace it anywhere practical.

## Deploy-Time Variables Required Now

### SIL production deploy
- `DATABENTO_API_KEY`
- `SIL_PROD_DISCORD_WEBHOOK_URL`
- `WEBULL_APP_KEY`
- `WEBULL_APP_SECRET`
- `WEBULL_ACCOUNT_ID`
- `WEBULL_ACCESS_TOKEN`

### MGC production deploy
- `DATABENTO_API_KEY`
- `MGC_PROD_DISCORD_WEBHOOK_URL`
- `WEBULL_APP_KEY`
- `WEBULL_APP_SECRET`
- `WEBULL_ACCOUNT_ID`
- `WEBULL_ACCESS_TOKEN`

### Override deploy
- `DATABENTO_API_KEY`
- `OVERRIDE_DISCORD_WEBHOOK_URL`

## Post-Rewrite Follow-Up

Git history has been rewritten, but upstream secrets still need rotation because they were
previously exposed. After rotation, notify any collaborators to discard old clones and
pull from the rewritten repository state only.

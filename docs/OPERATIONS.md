# Operations Runbook

## Safe Defaults
- Keep `LIVE_TRADING_ENABLED=false` until the target bot has passed local checks.
- Keep `MAX_LIVE_TRADES=0` while validating credentials and startup.
- For Tradovate, keep `TRADOVATE_LIVE=false` until demo validation is complete.
- Use `--paper-only` whenever you need strategy behavior without live broker execution.

## Local Status Commands
```bash
python bot/production/metals_sil_tradovate.py --paper-only --status
python bot/production/metals_override_tradovate.py --paper-only --status
python bot/production/metals_sil_rithmic.py --paper-only --status
python bot/production/metals_override_rithmic.py --paper-only --status
python bot/production/metals_sil_production.py --status
python bot/production/metals_mgc_production.py --status
python bot/production/metals_unified_paper.py --paper-only --status
```

## Local Validation Before Deploy
1. Verify the correct `.env` values are present or exported.
2. Run `python -m unittest discover -s tests -v`.
3. Run the relevant `--status` command.
4. If you touched deploy scripts, run `bash -n bot/deploy/<script>.sh`.
5. If you touched fetch scripts or runtime helpers, run `python -m compileall` on the changed files.

## Deploy Scripts
| Script | Purpose | Broker |
| --- | --- | --- |
| `bot/deploy/metals_sil_prod_deploy.sh` | SIL production deploy | Webull V2 |
| `bot/deploy/metals_mgc_prod_deploy.sh` | MGC production deploy | Webull V2 |
| `bot/deploy/metals_override_deploy.sh` | Override deploy in paper-only mode | Tradovate entry point |

## Deploy Workflow
1. Export the required environment variables in your shell, including `DEPLOY_SERVER` and `DEPLOY_SSH_KEY`.
2. Run the appropriate deploy script from the repo root.
3. Confirm the remote service comes up with `systemctl status`.
4. Inspect `journalctl` and the rotating bot log under `bot/production/logs/`.
5. Leave live trading disabled until broker/demo validation has completed.

## Remote Monitoring
- `journalctl -u <service> -f`: live service output.
- `systemctl status <service>`: service state.
- `tail -100 <remote>/bot/production/logs/<log>.log`: rotating bot log.
- `cat <remote>/bot/production/<state_file>.json`: tracker state file.

The exact paths are printed by each deploy script after a successful deploy.

## Emergency Actions
- For Webull deploys, the deploy scripts document a `STOP` file in `bot/execution/` as the emergency halt path.
- For any live broker issue, disable `LIVE_TRADING_ENABLED`, restart the service, and verify the broker-side position state directly before re-enabling anything.
- If a secret is exposed, rotate it first and then follow [Security Rotation](SECURITY_ROTATION.md).

## What Still Needs Manual Verification
- External secrets must still be rotated in their upstream services if old values were ever exposed.
- Rithmic runtime behavior still needs verification on a real approved account once API access is available.
- Deploy scripts have been syntax-checked locally, but each target host still needs a real post-deploy smoke check.

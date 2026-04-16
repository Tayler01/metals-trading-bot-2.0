# Audit And Remediation Log

## Scope
This document summarizes the repo audit and the remediation work completed during the April 2026 cleanup pass.

## Completed Remediation Work

### 1. Secrets And Repo Hygiene
- Removed hard-coded secrets from tracked deploy scripts.
- Replaced embedded credentials with deploy-time environment variables.
- Rewrote Git history to remove the compromised values from the public repo history.
- Added a security rotation runbook for the remaining manual credential rotation work.

### 2. Tradovate Exit Safety
- Removed unsafe close behavior based on opposite-direction `placeOrder`.
- Standardized close behavior on `liquidatePosition`.
- Hardened emergency-close logic so it will not fall back to an unsafe order path.

### 3. Tradovate Position Reconciliation
- Added contract-aware position mapping in the Tradovate execution layer.
- Fixed the SIL Tradovate runtime so flat-account checks and entry gating use the correct instrument position.

### 4. Startup And Import Hardening
- Added `execution_bootstrap.py`.
- Live entry points now fail fast when the required broker module or dependency is missing.
- `--paper-only` remains the explicit bypass for strategy-only operation.

### 5. Webull Runtime Consolidation
- Removed remaining dependencies on the deleted legacy Webull execution module.
- Standardized SIL, MGC, and unified paper entry points on `webull_metals_trade_v2.py`.

### 6. Setup And Deploy Cleanup
- Added root dependency manifests.
- Reworked deploy scripts to match the current `bot/production` and `bot/execution` layout.
- Updated env documentation and safe deploy defaults.
- Fixed the April data fetch script to use explicit contract symbols and repo-level env discovery.

### 7. Market Data And CLI Safety
- Removed price-threshold routing fallbacks from live bots.
- Standardized Databento tracker routing on subscribed symbology.
- Added console-safe printing to prevent `UnicodeEncodeError` on Windows terminals.

### 8. Automated Validation
- Added smoke tests for startup and `--status` behavior.
- Added regression tests for stop handling and forced-close accounting.
- Added a GitHub Actions workflow that runs the repo test suite on Ubuntu and Windows.

### 9. Documentation Normalization
- Reworked the setup, architecture, operations, and audit docs into repo-level runbooks.
- Cleaned the older reference docs to remove encoding noise, align them with the current runtime, and avoid stale margin/pricing guidance.
- Expanded the env template and contributor guidance so the docs now match the repo's actual runtime behavior.

## Remaining Work

### High Priority
- Rotate any external credentials that were exposed before the history rewrite if that has not already been done.
- Run real post-deploy smoke checks on each target Linux host after the next deploy.
- Keep MGC live-disabled until slippage and execution economics justify deployment.

### Medium Priority
- Add stricter data-quality validation inside the backtest loader for duplicates, mixed contracts, and bad bars.
- Expand regression coverage around the strategy core beyond the current stop and force-close paths.
- Reduce duplication across the production entry points so future fixes land once instead of drifting.

### Lower Priority
- Add host-specific deploy notes once the current server layout is stable.

## Supporting Documents
- [Project Status](PROJECT_STATUS.md)
- [Bug Log](BUG_LOG.md)
- [Security Rotation](SECURITY_ROTATION.md)
- [Operations Runbook](OPERATIONS.md)

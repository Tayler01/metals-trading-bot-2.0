# Rithmic API Reference Snapshot

Reference notes for the Rithmic integration path in this repo. Use the official Rithmic materials as the authority for current commercial terms, connectivity requirements, and approval steps.

## Overview
- Rithmic exposes multiple API tiers for execution and market-data access.
- This repo is oriented around the R|Protocol-style plant model through a Python wrapper.
- Operational code for the repo lives in `bot/execution/rithmic_metals_trade.py`.

## API Tiers

### R|Protocol API
- WebSocket plus Protocol Buffers transport.
- Plant-based architecture:
  - `TICKER_PLANT` for live market data
  - `HISTORY_PLANT` for historical data
  - `ORDER_PLANT` for order management
- Best fit for custom applications and wrappers such as `async_rithmic`.

### R|API+
- Compiled library for normalized exchange access.

### R|Diamond API
- Lower-latency specialized interface with stricter access requirements.

### R|FIX API
- FIX-based execution path for teams already operating a FIX workflow.

## Connection Model
- Separate authenticated connections per plant.
- Network and firewall requirements are published by Rithmic.
- Paper/simulation and live environments exist, but access is approval-gated.

## Repo Notes
- `requirements-rithmic.txt` currently pins the Python dependency used by the repo.
- The Rithmic entry points fail fast if the dependency is missing unless `--paper-only` is used.
- Real host-level validation is still outstanding once API approval is available.

## Commercial Notes
- Pricing, approval requirements, and access terms are intentionally omitted here because they can change.
- Contact Rithmic directly for current access and commercial details.

## Reference Links
- APIs overview: https://www.rithmic.com/apis
- API request form: https://www.rithmic.com/api-request
- Firewall configuration: https://www.rithmic.com/post/rithmic-posts-configuration-info-for-use-by-customer-firewalls

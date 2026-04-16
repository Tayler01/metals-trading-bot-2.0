import importlib
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_DIR = REPO_ROOT / "bot" / "production"

if str(PRODUCTION_DIR) not in sys.path:
    sys.path.insert(0, str(PRODUCTION_DIR))


@contextmanager
def tracker_for(module_name: str, config_name: str):
    module = importlib.import_module(module_name)
    with tempfile.TemporaryDirectory() as tmpdir:
        original_base_dir = module.BASE_DIR
        module.BASE_DIR = tmpdir
        try:
            tracker = module.InstrumentTracker(getattr(module, config_name))
            yield module, tracker, Path(tmpdir)
        finally:
            module.BASE_DIR = original_base_dir


class TradeLogicTests(unittest.TestCase):
    def test_mgc_v2_fill_adjusting_skips_stop_processing(self) -> None:
        with tracker_for("bot.production.metals_mgc_production", "MGC_CONFIG") as (module, tracker, _):
            trade = tracker.open_trade(
                module.LONG,
                entry_price=100.0,
                extreme=100.0,
                signal_type="ELEPHANT",
                ts_str="04/15 12:00:00",
                body_ticks=5.0,
                lock_until_ts=0.0,
            )
            trade.fill_adjusting = True

            closed = tracker.check_stops(
                h=110.0,
                l=0.0,
                ts_unix=100.0,
                ts_str="04/15 12:00:01",
            )

            self.assertEqual([], closed)
            self.assertEqual(1, len(tracker.open_trades))
            self.assertEqual(1, trade.bars_held)
            self.assertEqual(100.0, trade.extreme_since_entry)

    def test_mgc_v2_profit_lock_skip_when_tp_limit_pending(self) -> None:
        with tracker_for("bot.production.metals_mgc_production", "MGC_CONFIG") as (module, tracker, _):
            trade = tracker.open_trade(
                module.LONG,
                entry_price=100.0,
                extreme=100.0,
                signal_type="ELEPHANT",
                ts_str="04/15 12:00:00",
                body_ticks=5.0,
                lock_until_ts=0.0,
            )
            trade.extreme_since_entry = 102.0
            trade.tp_limit_pending = True

            closed = tracker.check_stops(
                h=102.0,
                l=101.4,
                ts_unix=100.0,
                ts_str="04/15 12:00:01",
            )

            self.assertEqual([], closed)
            self.assertEqual("OPEN", trade.status)
            self.assertEqual(1, len(tracker.open_trades))
            self.assertEqual(0, tracker.today.trades_closed)

    def test_mgc_v2_lock_override_releases_bar_lock(self) -> None:
        with tracker_for("bot.production.metals_mgc_production", "MGC_CONFIG") as (module, tracker, _):
            trade = tracker.open_trade(
                module.LONG,
                entry_price=100.0,
                extreme=100.0,
                signal_type="ELEPHANT",
                ts_str="04/15 12:00:00",
                body_ticks=5.0,
                lock_until_ts=200.0,
            )
            trade.extreme_since_entry = 101.6

            closed = tracker.check_stops(
                h=101.6,
                l=101.4,
                ts_unix=100.0,
                ts_str="04/15 12:00:01",
            )

            self.assertEqual(1, len(closed))
            self.assertEqual(0, len(tracker.open_trades))
            self.assertAlmostEqual(101.5, closed[0].exit_price, places=6)
            self.assertAlmostEqual(15.0, closed[0].pnl_ticks, places=6)

    def test_tradovate_breakeven_floor_closes_at_be_stop(self) -> None:
        with tracker_for("bot.production.metals_sil_tradovate", "MGC_CONFIG") as (module, tracker, _):
            trade = tracker.open_trade(
                module.LONG,
                entry_price=100.0,
                extreme=100.0,
                signal_type="ELEPHANT",
                ts_str="04/15 12:00:00",
                body_ticks=5.0,
                lock_until_ts=0.0,
            )
            trade.extreme_since_entry = 101.0

            closed = tracker.check_stops(
                h=101.0,
                l=100.2,
                ts_unix=100.0,
                ts_str="04/15 12:00:01",
            )

            self.assertEqual(1, len(closed))
            self.assertAlmostEqual(100.3, closed[0].exit_price, places=6)
            self.assertAlmostEqual(3.0, closed[0].pnl_ticks, places=6)

    def test_tradovate_force_close_updates_short_stats(self) -> None:
        with tracker_for("bot.production.metals_sil_tradovate", "MGC_CONFIG") as (module, tracker, state_dir):
            tracker.open_trade(
                module.SHORT,
                entry_price=100.0,
                extreme=100.0,
                signal_type="ELEPHANT",
                ts_str="04/15 12:00:00",
                body_ticks=5.0,
                lock_until_ts=0.0,
            )

            closed = tracker.force_close_all(
                close_price=98.5,
                ts_str="04/15 12:05:00",
                reason="DISCONNECT_CLOSE",
            )

            self.assertEqual(1, len(closed))
            self.assertEqual("DISCONNECT_CLOSE", closed[0].status)
            self.assertAlmostEqual(15.0, closed[0].pnl_ticks, places=6)
            self.assertEqual(0, len(tracker.open_trades))
            self.assertEqual(1, tracker.today.trades_closed)
            self.assertEqual(1, tracker.today.short_trades)
            self.assertEqual(1, tracker.all_time_trades)
            self.assertTrue(any(state_dir.glob("*_tradovate_state.json")))

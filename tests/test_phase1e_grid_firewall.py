"""
tests/test_phase1e_grid_firewall.py — شبكة التبريد وجدار الحماية لكل زوج (1-هـ)
=============================================================================
وسيط مُحاكى وقاعدة بيانات في الذاكرة؛ لا شبكة ولا MT5.
المثال المرجعي (EURUSD، سلة شراء، سبريد 1 pip):
  0.01 عند 1.1000 ثم 0.02 عند 1.0975 ثم 0.03 عند 1.0950 ثم SELL STOP 0.06 عند 1.0930.
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(ROOT, "backend"), ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pandas as pd  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import agents.execution_agent as execution  # noqa: E402
import agents.monitor_agent as mon  # noqa: E402
import core.mt5_connector as connector  # noqa: E402
import models.database as database  # noqa: E402
from config import MAGIC_NUMBERS, STRATEGY  # noqa: E402
from core.grid_firewall import GridFirewall  # noqa: E402
from core.safe_execution_gateway import SafeExecutionGateway  # noqa: E402

MAGIC = MAGIC_NUMBERS["live_engine"]
PIP = 0.0001


def memory_sessions():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    database.Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


def run(coro):
    return asyncio.run(coro)


class FakeBroker:
    """وسيط Hedging: يفعّل أوامر Stop وينفذ وقف الخسارة عند تحريك السعر. قيمة البيب 10$ للوت."""
    _use_yfinance = True
    connected = True

    def __init__(self):
        self.positions, self.orders, self.history = {}, {}, {}
        self.bid, self.spread = {}, 1.0
        self.balance = 10_000.0
        self.equity_override = None
        self.hedging = True
        self.readable = True
        self.reject_pending = None
        self.commission, self.swap = {}, {}
        self.cancel_log, self.close_log = [], []
        self._ticket, self._seq = 100, 0

    # ── السعر ────────────────────────────────────────────────────────
    def price(self, bid, symbol="EURUSD", trigger=True):
        self.bid[symbol] = round(bid, 5)
        ask = self._ask(symbol)
        for t, o in list(self.orders.items()):
            if not trigger or o["symbol"] != symbol or o["type"] == "OTHER":
                continue
            sell = o["type"] == "SELL_STOP"
            if (bid <= o["price"] + 1e-9) if sell else (ask >= o["price"] - 1e-9):
                fill = min(o["price"], bid) if sell else max(o["price"], ask)
                self.orders.pop(t)
                self._add(t, symbol, "SELL" if sell else "BUY", o["volume"], fill, 0.0, o["comment"], o["magic"])
        for t, p in list(self.positions.items()):
            if p["symbol"] != symbol or not p["sl"]:
                continue
            buy = p["type"] == "BUY"
            if (bid <= p["sl"] + 1e-9) if buy else (ask >= p["sl"] - 1e-9):
                self._finish(t, p["sl"], "SL")

    def ask_price(self, ask, symbol="EURUSD"):
        self.price(ask - self.spread * self._pip(symbol), symbol)

    @staticmethod
    def _pip(symbol):
        return 0.01 if "JPY" in symbol else PIP

    def _ask(self, symbol):
        return round(self.bid[symbol] + self.spread * self._pip(symbol), 5)

    def _pnl(self, p, price):
        sign = 1 if p["type"] == "BUY" else -1
        return (price - p["open_price"]) * sign / self._pip(p["symbol"]) * 10.0 * p["volume"]

    def _view(self, p):
        cur = self.bid[p["symbol"]] if p["type"] == "BUY" else self._ask(p["symbol"])
        return {**p, "current_price": cur, "profit": self._pnl(p, cur), "swap": self.swap.get(p["ticket"], 0.0)}

    def _add(self, ticket, symbol, direction, lot, price, sl, comment, magic):
        self._seq += 1
        self.positions[ticket] = {
            "ticket": ticket, "symbol": symbol, "type": direction, "volume": lot, "open_price": price,
            "sl": sl, "tp": 0.0, "comment": comment, "magic": magic,
            "open_time": (datetime(2026, 1, 1) + timedelta(seconds=self._seq)).isoformat(),
        }

    def open(self, symbol, direction, lot, sl=0.0, comment="", magic=MAGIC):
        self._ticket += 1
        price = self._ask(symbol) if direction == "BUY" else self.bid[symbol]
        self._add(self._ticket, symbol, direction, lot, price, sl, comment, magic)
        return self._ticket

    def _finish(self, ticket, price, reason):
        p = self.positions.pop(ticket)
        self.history[ticket] = {"pnl": self._pnl(p, price) + self.commission.get(ticket, 0.0), "reason": reason}

    # ── واجهة الموصل ─────────────────────────────────────────────────
    def get_trading_snapshot(self):
        if not self.readable:
            return None
        return [dict(o) for o in self.orders.values()], self.get_open_positions()

    def get_open_positions(self, symbol=None):
        return [self._view(p) for p in self.positions.values() if symbol in (None, p["symbol"])]

    def get_tick(self, symbol):
        if symbol not in self.bid:
            return None
        return {"symbol": symbol, "bid": self.bid[symbol], "ask": self._ask(symbol), "spread": self.spread}

    def get_digits(self, symbol):
        return 3 if "JPY" in symbol else 5

    def get_account(self):
        equity = self.equity_override if self.equity_override is not None else self.balance
        return {"balance": self.balance, "equity": equity, "free_margin": self.balance, "leverage": 100}

    def is_hedging_account(self):
        return self.hedging

    def modify_sl(self, ticket, sl):
        if ticket not in self.positions:
            return False
        self.positions[ticket]["sl"] = sl
        return True

    def place_stop_order(self, symbol, direction, lot, price, comment="GF_HEDGE"):
        if self.reject_pending:
            return {"success": False, "error": self.reject_pending}
        self._ticket += 1
        self.orders[self._ticket] = {"ticket": self._ticket, "symbol": symbol, "type": f"{direction}_STOP",
                                     "volume": lot, "price": price, "magic": MAGIC, "comment": comment}
        return {"success": True, "ticket": self._ticket, "price": price}

    def cancel_order(self, ticket):
        self.cancel_log.append(ticket)
        return self.orders.pop(ticket, None) is not None

    def close_position(self, ticket, comment=""):
        if ticket not in self.positions:
            return False
        self.close_log.append((ticket, comment))
        self._finish(ticket, self._view(self.positions[ticket])["current_price"], "OTHER")
        return True

    def close_all_positions(self, symbol=None, reason="", magic_numbers=None):
        for p in self.get_open_positions(symbol):
            self.close_position(p["ticket"], reason)

    def position_commission(self, ticket):
        return self.commission.get(ticket, 0.0)

    def closed_position_result(self, ticket):
        return self.history.get(ticket)


class GridBase(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(STRATEGY, {"grid_firewall_enabled": True})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.broker = FakeBroker()
        self.sessions = memory_sessions()
        self.now = [1000.0]
        self.grid = self.new_grid()
        self.log = []

    def new_grid(self):
        return GridFirewall(self.broker, session_factory=self.sessions, clock=lambda: self.now[0])

    def step(self):
        events = self.grid.run()
        self.log += events
        return events

    def move(self, bid, symbol="EURUSD"):
        self.broker.price(bid, symbol)
        return self.step()

    def build(self, direction="BUY", symbol="EURUSD", asks=(1.1000, 1.0975, 1.0950), levels=3):
        """يفتح عقود الشبكة عبر entry_check/entry_order كما يفعل منفذ الصفقات."""
        tickets = []
        for price in asks[:levels]:
            if direction == "BUY":
                self.broker.ask_price(price, symbol)
            else:
                self.broker.price(price, symbol)
            self.step()
            ok, level, why = self.grid.entry_check(symbol, direction, self.broker.get_open_positions(symbol))
            self.assertTrue(ok, why)
            order = self.grid.entry_order(symbol, direction, level, price)
            tickets.append(self.broker.open(symbol, direction, order["lot_override"],
                                            order["stop_loss"], order["order_comment"]))
            self.step()
        return tickets

    def hedges(self, symbol="EURUSD"):
        return [p for p in self.broker.get_open_positions(symbol) if p["comment"] == "GF_HEDGE"]

    def cycles(self):
        db = self.sessions()
        try:
            return [(c.symbol, c.status, c.close_reason, c.net_usd)
                    for c in db.query(database.GridCycle).order_by(database.GridCycle.id)]
        finally:
            db.close()

    def pending(self):
        self.assertEqual(len(self.broker.orders), 1, self.broker.orders)
        return next(iter(self.broker.orders.values()))


# ── 1. العقود الثلاثة والأمر المعلق ───────────────────────────────────
class EntryRulesTests(GridBase):
    def test_three_levels_then_pending_hedge_twenty_pips_under_the_third(self):
        tickets = self.build()
        positions = {p["ticket"]: p for p in self.broker.get_open_positions()}
        self.assertEqual([positions[t]["volume"] for t in tickets], [0.01, 0.02, 0.03])
        self.assertEqual([positions[t]["comment"] for t in tickets], ["GF1_BUY", "GF2_BUY", "GF3_BUY"])
        self.assertAlmostEqual(positions[tickets[0]]["sl"], 1.0850, places=5)  # وقف طوارئ 150 pip
        order = self.pending()
        self.assertEqual((order["type"], order["volume"], order["comment"]), ("SELL_STOP", 0.06, "GF_HEDGE"))
        self.assertAlmostEqual(order["price"], 1.0930, places=5)

    def test_no_pending_before_the_third_trade(self):
        self.build(levels=2)
        self.assertEqual(self.broker.orders, {})

    def test_no_fourth_trade_and_no_opposite_basket(self):
        self.build()
        positions = self.broker.get_open_positions("EURUSD")
        self.assertFalse(self.grid.entry_check("EURUSD", "BUY", positions)[0])
        self.assertFalse(self.grid.entry_check("EURUSD", "SELL", positions)[0])
        self.assertEqual(self.grid.entry_check("GBPUSD", "SELL", [])[:2], (True, 1))

    def test_closed_third_deletes_pending_and_allows_no_replacement_trade(self):
        tickets = self.build()
        self.broker.close_position(tickets[2], "manual")
        self.step()
        self.assertEqual(self.broker.orders, {})
        self.assertFalse(self.grid.entry_check("EURUSD", "BUY", self.broker.get_open_positions())[0])

    def test_sell_basket_is_mirrored(self):
        self.build("SELL", asks=(1.1000, 1.1025, 1.1050))
        order = self.pending()
        self.assertEqual((order["type"], order["volume"]), ("BUY_STOP", 0.06))
        self.assertAlmostEqual(order["price"], 1.1070, places=5)
        self.move(1.1071)                      # ask 1.1072: تفعّل
        hedge = self.hedges()[0]
        self.move(hedge["open_price"] + 10 * PIP)
        self.assertAlmostEqual(self.hedges()[0]["sl"], hedge["open_price"], places=5)

    def test_jpy_pair_uses_its_own_pip(self):
        self.build(symbol="USDJPY", asks=(150.00, 149.75, 149.50))
        self.assertAlmostEqual(self.pending()["price"], 149.30, places=3)


# ── 2. وقف التحوط وإعادة وضعه ─────────────────────────────────────────
class FirewallTests(GridBase):
    def fill_hedge(self):
        tickets = self.build()
        self.move(1.0930)
        hedge = self.hedges()[0]
        self.assertAlmostEqual(hedge["open_price"], 1.0930, places=5)
        self.assertEqual(self.broker.orders, {})
        return tickets, hedge

    def test_net_is_frozen_while_hedged_and_the_user_is_warned(self):
        self.fill_hedge()
        self.move(1.0925)
        first = self.cycles()[0][3]
        self.move(1.0928)
        self.assertAlmostEqual(self.cycles()[0][3], first, places=2)
        self.assertTrue(-23.5 < first < -22.0, first)
        warnings = [t for lvl, t in self.log if "القرار لك" in t]
        self.assertEqual(len(warnings), 1)
        self.now[0] += 601
        self.step()
        self.assertEqual(len([t for _, t in self.log if "القرار لك" in t]), 2)
        self.assertEqual(self.cycles()[0][1], "ACTIVE")

    def test_stop_moves_to_entry_only_after_ten_pips_and_never_moves_again(self):
        self.fill_hedge()
        self.move(1.09201 - PIP)              # ask 1.092001: ربح أقل من 10 pip
        self.assertEqual(self.hedges()[0]["sl"], 0.0)
        self.move(1.0919)                     # ask 1.0920: عشرة بالضبط
        self.assertAlmostEqual(self.hedges()[0]["sl"], 1.0930, places=5)
        self.move(1.0890)
        self.assertAlmostEqual(self.hedges()[0]["sl"], 1.0930, places=5)

    def test_replaced_at_the_same_level_once_price_is_five_pips_away(self):
        self.fill_hedge()
        self.move(1.0915)
        self.move(1.0930)                     # ask 1.0931 >= الدخول: أغلقه وقفه
        self.assertEqual(self.hedges(), [])
        self.assertEqual(self.broker.orders, {})
        self.move(1.09349)
        self.assertEqual(self.broker.orders, {})
        self.move(1.0935)
        self.assertAlmostEqual(self.pending()["price"], 1.0930, places=5)
        # لا حد لعدد المرات
        for _ in range(3):
            self.move(1.0930); self.move(1.0915); self.move(1.0930); self.move(1.0936)
            self.assertAlmostEqual(self.pending()["price"], 1.0930, places=5)

    def test_not_replaced_if_the_third_trade_closed(self):
        tickets, _ = self.fill_hedge()
        self.move(1.0915)
        self.broker.close_position(tickets[2], "manual")
        self.step()
        self.assertEqual(len(self.hedges()), 1)      # التحوط المفتوح يبقى
        self.move(1.0931)
        self.move(1.0940)
        self.assertEqual((self.hedges(), self.broker.orders), ([], {}))

    def test_hedge_closed_by_hand_is_not_replaced(self):
        _, hedge = self.fill_hedge()
        self.broker.close_position(hedge["ticket"], "manual")
        self.move(1.0945)
        self.move(1.0950)
        self.assertEqual(self.broker.orders, {})
        self.assertTrue(any("لن يُعاد وضعه" in t for _, t in self.log))

    def test_waits_for_history_before_replacing(self):
        _, hedge = self.fill_hedge()
        self.move(1.0915)
        self.broker.price(1.0940)
        result = self.broker.history.pop(hedge["ticket"])
        for _ in range(5):
            self.step()
        self.assertEqual(self.broker.orders, {})
        self.broker.history[hedge["ticket"]] = result
        self.step()
        self.assertEqual(len(self.broker.orders), 1)

    def test_deleted_pending_is_replaced_only_after_three_cycles(self):
        self.build()
        old = self.pending()["ticket"]
        self.broker.orders.clear()
        self.step(); self.step()
        self.assertEqual(self.broker.orders, {})
        self.step()
        self.assertNotEqual(self.pending()["ticket"], old)

    def test_triggered_order_not_yet_visible_as_position_is_not_duplicated(self):
        self.build()
        order = self.pending()
        self.broker.orders.clear()
        self.step()
        self.broker._add(order["ticket"], "EURUSD", "SELL", 0.06, 1.0930, 0.0, "", MAGIC)  # تعليق غيّره الوسيط
        self.broker.price(1.0930)
        self.step()
        self.assertEqual(self.broker.orders, {})
        self.assertEqual(len(self.broker.positions), 4)
        self.assertEqual(self.broker.cancel_log, [])

    def test_waits_when_price_already_passed_the_level(self):
        self.build(levels=2)
        self.broker.ask_price(1.0950)
        self.broker.open("EURUSD", "BUY", 0.03, 1.0800, "GF3_BUY")
        self.broker.price(1.0920)
        self.step()
        self.assertEqual(self.broker.orders, {})
        self.move(1.0936)
        self.assertAlmostEqual(self.pending()["price"], 1.0930, places=5)

    def test_rejected_order_is_retried_after_the_delay_only(self):
        self.broker.reject_pending = "Invalid price"
        self.build()
        self.broker.reject_pending = None
        self.step()
        self.assertEqual(self.broker.orders, {})
        self.now[0] += STRATEGY["grid_fw_retry_seconds"] + 1
        self.step()
        self.assertEqual(len(self.broker.orders), 1)
        self.assertEqual(len([1 for lvl, t in self.log if "لم يُوضع" in t]), 1)

    def test_repeating_rejection_is_logged_once(self):
        self.broker.reject_pending = "Market closed"
        self.build()
        for _ in range(4):
            self.now[0] += STRATEGY["grid_fw_retry_seconds"] + 1
            self.step()
        self.assertEqual(len([1 for _, t in self.log if "لم يُوضع" in t]), 1)

    def test_third_trade_is_recognised_if_the_broker_changes_its_comment(self):
        self.build(levels=2)
        self.broker.ask_price(1.0950)
        ticket = self.broker.open("EURUSD", "BUY", 0.03, 1.0800, "changed by broker")
        db = self.sessions()
        db.add(database.Trade(ticket=ticket, symbol="EURUSD", type=database.TradeType.BUY, comment="GF3_BUY"))
        db.commit(); db.close()
        self.step()
        self.assertAlmostEqual(self.pending()["price"], 1.0930, places=5)


# ── 3. إغلاق الزوج ───────────────────────────────────────────────────
class PairExitTests(GridBase):
    def assert_pair_flat(self, reason, symbol="EURUSD"):
        self.step()
        self.assertEqual(self.broker.get_open_positions(symbol), [])
        self.assertEqual([o for o in self.broker.orders.values() if o["symbol"] == symbol], [])
        row = [c for c in self.cycles() if c[0] == symbol][-1]
        self.assertEqual(row[1:3], ("CLOSED", reason))
        return row[3]

    def test_fifty_dollar_drawdown_closes_positions_and_pending(self):
        self.build(symbol="GBPUSD", asks=(1.3000, 1.2975, 1.2950))
        self.build()
        self.broker.price(1.0880, trigger=False)    # فجوة قبل تفعّل المعلق: -52$
        self.step()
        net = self.assert_pair_flat("Max_Loss")
        self.assertLessEqual(net, -50.0)
        # الزوج الآخر لا يُمس
        self.assertEqual(len(self.broker.get_open_positions("GBPUSD")), 3)
        self.assertEqual([o["symbol"] for o in self.broker.orders.values()], ["GBPUSD"])
        self.assertEqual(self.grid.entry_check("EURUSD", "BUY", [])[:2], (True, 1))

    def test_just_above_the_limit_stays_open(self):
        self.build()
        self.broker.price(1.0886, trigger=False)    # -48.4$
        self.step()
        self.assertEqual(len(self.broker.positions), 3)

    def test_closed_hedge_losses_commission_and_swap_count(self):
        tickets = self.build()
        for t in tickets:
            self.broker.commission[t] = -1.0
        self.broker.swap[tickets[0]] = -2.0
        self.move(1.0930)
        hedge = self.hedges()[0]
        self.broker.commission[hedge["ticket"]] = -1.0
        self.step()
        self.broker.close_position(hedge["ticket"], "manual")
        self.broker.history[hedge["ticket"]] = {"pnl": -20.0, "reason": "SL"}   # انزلاق على وقف التحوط
        self.broker.price(1.0940, trigger=False)    # العقود -16$ و-20$ تحوط و-3$ عمولة و-2$ سواب = -41$
        self.step()
        self.assertAlmostEqual(self.cycles()[0][3], -41.0, places=1)
        self.broker.history[hedge["ticket"]] = {"pnl": -20.0, "reason": "SL"}
        self.broker.price(1.0924, trigger=False)    # -50.6$
        self.step()
        self.assert_pair_flat("Max_Loss")

    def test_profit_target_closes_the_pair_and_deletes_pending(self):
        self.build()
        self.move(1.0974)                           # صافي +4.4$: دون الهدف
        self.assertEqual(len(self.broker.positions), 3)
        self.move(1.0976)
        net = self.assert_pair_flat("Target")
        self.assertGreaterEqual(net, 5.0)

    def test_all_grid_trades_closed_closes_the_hedge(self):
        tickets = self.build()
        self.move(1.0930)
        for t in tickets:
            self.broker.close_position(t, "manual")
        self.step()
        self.assert_pair_flat("Grid_Closed")

    def test_manual_trades_are_left_alone(self):
        self.broker.price(1.1000)
        manual = self.broker.open("EURUSD", "BUY", 1.0, magic=0)
        approved = self.broker.open("EURUSD", "BUY", 1.0, comment="TA_MANUAL_BUY")
        self.move(1.0800)
        self.assertEqual({manual, approved}, set(self.broker.positions))
        self.assertEqual(self.cycles(), [])
        self.assertEqual(self.grid.entry_check("EURUSD", "SELL", self.broker.get_open_positions())[:2], (True, 1))

    def test_old_system_basket_gets_the_limits_but_no_hedge(self):
        self.broker.price(1.1000)
        for _ in range(4):
            self.broker.open("EURUSD", "BUY", 0.01, comment="SG_BUY_7")
        self.step()
        self.assertEqual(self.broker.orders, {})
        self.assertFalse(self.grid.entry_check("EURUSD", "BUY", self.broker.get_open_positions())[0])
        self.move(1.0874)                           # -50.4$ تقريباً
        self.assert_pair_flat("Max_Loss")

    def test_failed_close_is_retried_and_reported_once(self):
        self.build()
        real = self.broker.close_position
        self.broker.close_position = lambda *a, **k: False
        self.broker.price(1.0880, trigger=False)
        self.step(); self.step()
        self.assertEqual(self.cycles()[0][1], "CLOSING")
        self.assertFalse(self.grid.entry_check("EURUSD", "BUY", self.broker.get_open_positions())[0])
        self.assertEqual(len([1 for _, t in self.log if "لم يُغلق" in t]), 3)
        self.broker.close_position = real
        self.step()
        self.assert_pair_flat("Max_Loss")


class PersistenceTests(GridBase):
    def test_restart_keeps_the_pending_order_and_the_halt(self):
        self.build()
        ticket = self.pending()["ticket"]
        self.grid = self.new_grid()
        self.step(); self.step()
        self.assertEqual(self.pending()["ticket"], ticket)
        self.move(1.0930)
        self.broker.close_position(ticket, "manual")
        self.step()
        self.grid = self.new_grid()
        self.move(1.0945)
        self.assertEqual(self.broker.orders, {})
        self.assertEqual(len(self.cycles()), 1)

    def test_unreadable_terminal_changes_nothing(self):
        self.build()
        before = self.cycles()
        self.broker.readable = False
        self.broker.positions.clear()
        self.broker.orders.clear()
        self.assertEqual(self.grid.run(), [])
        self.assertEqual(self.cycles(), before)


# ── 4. الوكلاء والبوابة ───────────────────────────────────────────────
class ExecutionAgentTests(GridBase):
    def agent(self):
        agent = execution.ExecutionAgent(self.broker)
        agent.grid = self.grid
        agent.log = AsyncMock()
        agent.bus = MagicMock(publish=AsyncMock())

        async def fill(**kw):
            ticket = self.broker.open(kw["symbol"], kw["direction"], kw["lot_override"],
                                      kw["stop_loss"], kw["order_comment"])
            return {"success": True, "ticket": ticket, "lot": kw["lot_override"], "sl": kw["stop_loss"], "tp": 0.0}
        agent.gateway.execute_signal = AsyncMock(side_effect=fill)
        return agent

    def signal(self, agent, ask, symbol="EURUSD", direction="BUY"):
        self.broker.ask_price(ask, symbol)
        run(agent._process_signal({"symbol": symbol, "direction": direction}))
        return agent.gateway.execute_signal.await_count

    def test_signals_build_the_grid_and_place_the_hedge_with_the_third(self):
        agent = self.agent()
        self.assertEqual(self.signal(agent, 1.1000), 1)
        self.assertEqual(self.signal(agent, 1.0990), 1)      # تراجع 10 pip: لا يكفي
        self.assertEqual(self.signal(agent, 1.0975), 2)
        self.assertEqual(self.signal(agent, 1.0949), 3)
        self.assertEqual([p["volume"] for p in self.broker.get_open_positions()], [0.01, 0.02, 0.03])
        self.assertAlmostEqual(self.pending()["price"], 1.0929, places=5)  # دون انتظار دورة المراقبة
        self.assertEqual(self.signal(agent, 1.0920), 3)      # لا عقد رابع

    def test_the_old_global_cap_does_not_apply(self):
        agent = self.agent()
        for i, symbol in enumerate(["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "EURGBP"], 1):
            self.assertEqual(self.signal(agent, 1.1000, symbol), i)

    def test_soft_drawdown_blocks_entries(self):
        agent = self.agent()
        self.broker.equity_override = 9_690.0
        self.assertEqual(self.signal(agent, 1.1000), 0)
        with patch.dict(STRATEGY, {"grid_fw_soft_dd_blocks_entries": False}):
            self.assertEqual(self.signal(agent, 1.1000), 1)

    def test_netting_or_unknown_account_is_refused(self):
        agent = self.agent()
        for value in (False, None):
            self.broker.hedging = value
            self.assertEqual(self.signal(agent, 1.1000), 0)

    def test_gateway_uses_the_level_lot_stop_and_comment(self):
        self.broker.ask_price(1.0950)
        bars = pd.DataFrame({k: [1.095] * 100 for k in ("open", "high", "low", "close", "volume")})
        self.broker.get_ohlcv = lambda *a, **k: bars
        self.broker.get_pip_value = lambda s: 10.0
        gateway = SafeExecutionGateway(self.broker)
        gateway.bus = MagicMock(emit_trade_opened=AsyncMock())
        gateway._save_trade_to_db = MagicMock()
        gateway._record_trade_vector = MagicMock()
        gateway._trace_position_loop = AsyncMock()
        order = self.grid.entry_order("EURUSD", "BUY", 3, 1.0950)
        res = run(gateway.execute_signal("EURUSD", None, None, None, None, direction="BUY",
                                         vote_confidence=70.0, **order))
        self.assertTrue(res["success"], res)
        self.assertEqual((res["lot"], res["tp"]), (0.03, 0.0))
        self.assertAlmostEqual(res["sl"], 1.0800, places=5)
        self.assertEqual(gateway._save_trade_to_db.call_args.kwargs["comment"], "GF3_BUY")
        gateway._record_trade_vector.assert_called_once()    # يبقى ضمن حلقة التعلّم


class MonitorAgentTests(GridBase):
    def agent(self):
        agent = mon.MonitorAgent(self.broker)
        agent.grid = self.grid
        agent.log = AsyncMock()
        agent.bus = MagicMock(publish=AsyncMock(), emit_dd_alert=AsyncMock())
        agent._report_stalled_agents = lambda: None
        agent._get_db_trade = lambda ticket: None
        agent._sync_closed_trades = AsyncMock()
        return agent

    def test_monitor_runs_the_firewall_without_smart_hedge_or_breakeven(self):
        self.build(levels=1)
        agent = self.agent()
        agent._activate_hedge = AsyncMock()
        self.broker.equity_override = 9_730.0                 # تراجع 2.7%: نطاق التحوط الذكي
        self.broker.price(1.1060)                             # ربح 59 pip: كان سيُفعّل التعادل
        self.broker.positions[next(iter(self.broker.positions))]["comment"] = "GF1_BUY"
        with patch.dict(STRATEGY, {"grid_fw_profit_target_usd": 100.0}):
            run(agent.run_cycle())
        agent._activate_hedge.assert_not_awaited()
        self.assertAlmostEqual(self.broker.get_open_positions()[0]["sl"], 1.0850, places=5)
        agent._sync_closed_trades.assert_awaited_once()

    def test_monitor_closes_at_the_pair_target_not_the_old_two_dollars(self):
        self.build(levels=1)
        agent = self.agent()
        self.broker.price(1.1030)                             # +2.9$
        run(agent.run_cycle())
        self.assertEqual(len(self.broker.positions), 1)
        self.broker.price(1.1052)
        run(agent.run_cycle())
        self.assertEqual(self.broker.positions, {})

    def test_approved_manual_trade_keeps_its_breakeven(self):
        self.broker.price(1.1000)
        ticket = self.broker.open("EURUSD", "BUY", 0.01, 1.0900, "TA_MANUAL_BUY")
        self.broker.price(1.1025)
        run(self.agent().run_cycle())
        self.assertAlmostEqual(self.broker.positions[ticket]["sl"], 1.10030, places=5)

    def test_switch_off_restores_the_previous_rules(self):
        agent = self.agent()
        agent.grid = MagicMock()
        self.broker.price(1.1000)
        self.broker.equity_override = 9_730.0
        agent._activate_hedge = AsyncMock()
        with patch.dict(STRATEGY, {"grid_firewall_enabled": False}):
            run(agent.run_cycle())
        agent._activate_hedge.assert_awaited_once()
        agent.grid.run.assert_not_called()


# ── 5. موصل MT5 ──────────────────────────────────────────────────────
class FakeMT5(SimpleNamespace):
    TRADE_ACTION_DEAL, TRADE_ACTION_PENDING, TRADE_ACTION_SLTP, TRADE_ACTION_REMOVE = 1, 5, 6, 8
    ORDER_TYPE_BUY, ORDER_TYPE_SELL, ORDER_TYPE_BUY_STOP, ORDER_TYPE_SELL_STOP = 0, 1, 4, 5
    ORDER_TIME_GTC, ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 0, 1, 2
    TRADE_RETCODE_DONE, TRADE_RETCODE_PLACED = 10009, 10008
    ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 0, 2
    DEAL_ENTRY_IN, DEAL_ENTRY_OUT, DEAL_ENTRY_OUT_BY, DEAL_REASON_SL = 0, 1, 3, 4

    def __init__(self):
        super().__init__(sent=[], orders=[], positions=[], deals=[], reads=[],
                         trade_mode=0, margin_mode=2)

    def account_info(self):
        return SimpleNamespace(trade_mode=self.trade_mode, margin_mode=self.margin_mode)

    def symbol_info(self, symbol):
        return SimpleNamespace(digits=5, visible=True, filling_mode=2)

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(bid=1.0950, ask=1.0951)

    def orders_get(self, symbol=None):
        self.reads.append("orders")
        return self.orders

    def positions_get(self, symbol=None, ticket=None):
        self.reads.append("positions")
        if self.positions is None:
            return None
        return [p for p in self.positions if ticket in (None, p.ticket)]

    def history_deals_get(self, position=None):
        return self.deals

    def order_send(self, request):
        self.sent.append(request)
        return SimpleNamespace(retcode=10009, order=555, price=request.get("price"), comment="")

    def last_error(self):
        return (0, "")


def mt5_position(ticket=7, magic=MAGIC):
    return SimpleNamespace(ticket=ticket, symbol="EURUSD", type=0, volume=0.01, price_open=1.1, price_current=1.095,
                           sl=0.0, tp=0.0, profit=-5.0, swap=0.0, comment="GF1_BUY", magic=magic, time=0)


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.mt5 = FakeMT5()
        for target, value in (("mt5", self.mt5), ("MT5_AVAILABLE", True), ("LIVE_TRADING_ENABLED", False)):
            patcher = patch.object(connector, target, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.conn = connector.MT5Connector()
        self.conn.connected = True

    def test_pending_request(self):
        res = self.conn.place_stop_order("EURUSD", "SELL", 0.06, 1.0930)
        self.assertEqual(res, {"success": True, "ticket": 555, "price": 1.0930})
        req = self.mt5.sent[0]
        self.assertEqual((req["action"], req["type"], req["volume"], req["sl"], req["tp"], req["magic"], req["comment"]),
                         (5, 5, 0.06, 0.0, 0.0, MAGIC, "GF_HEDGE"))

    def test_real_account_without_live_flag_places_nothing(self):
        self.mt5.trade_mode = 2
        self.assertFalse(self.conn.place_stop_order("EURUSD", "SELL", 0.06, 1.0930)["success"])
        self.assertEqual(self.mt5.sent, [])

    def test_modify_sl_identifies_the_position(self):
        self.mt5.positions = [mt5_position()]
        self.assertTrue(self.conn.modify_sl(7, 1.0930))
        req = self.mt5.sent[0]
        self.assertEqual((req["action"], req["symbol"], req["position"], req["sl"]), (6, "EURUSD", 7, 1.0930))
        self.assertNotIn("ticket", req)

    def test_close_all_deletes_system_pending_orders_first(self):
        order = lambda t, magic: SimpleNamespace(ticket=t, symbol="EURUSD", type=5, volume_current=0.06,
                                                 price_open=1.093, magic=magic, comment="GF_HEDGE")
        self.mt5.orders = [order(1, MAGIC), order(2, 0)]
        self.mt5.positions = [mt5_position()]
        self.conn.close_all_positions(reason="Emergency_DD")
        self.assertEqual([(r["action"], r.get("order", r.get("position"))) for r in self.mt5.sent], [(8, 1), (1, 7)])

    def test_snapshot_reads_orders_first_and_fails_closed(self):
        self.mt5.positions = [mt5_position()]
        orders, positions = self.conn.get_trading_snapshot()
        self.assertEqual((orders, [p["ticket"] for p in positions]), ([], [7]))
        self.assertEqual(self.mt5.reads, ["orders", "positions"])
        for attr in ("orders", "positions"):
            setattr(self.mt5, attr, None)
            self.assertIsNone(self.conn.get_trading_snapshot())
            setattr(self.mt5, attr, [])
        self.conn.connected = False
        self.assertIsNone(self.conn.get_trading_snapshot())

    def test_closed_result_sums_costs_and_reads_the_reason(self):
        deal = lambda entry, reason, profit, t: SimpleNamespace(entry=entry, reason=reason, profit=profit,
                                                                commission=-0.2, swap=-0.1, fee=0.0, time=t)
        self.mt5.deals = [deal(0, 3, 0.0, 1)]
        self.assertIsNone(self.conn.closed_position_result(7))
        self.mt5.deals = [deal(0, 3, 0.0, 1), deal(1, 4, -1.0, 2)]
        result = self.conn.closed_position_result(7)
        self.assertAlmostEqual(result["pnl"], -1.6)
        self.assertEqual(result["reason"], "SL")
        self.assertAlmostEqual(self.conn.position_commission(8), -0.4)

    def test_netting_account_is_detected(self):
        self.assertTrue(self.conn.is_hedging_account())
        self.mt5.margin_mode = 0
        self.assertFalse(self.conn.is_hedging_account())


class PaperModeTests(unittest.TestCase):
    def test_pending_triggers_and_its_stop_closes_it(self):
        sessions = memory_sessions()
        conn = connector.MT5Connector()
        conn._use_yfinance = True
        price = {"bid": 1.0950}
        conn.get_tick = lambda s: {"bid": price["bid"], "ask": price["bid"] + PIP, "spread": 1.0}
        with patch.object(database, "SessionLocal", sessions):
            ticket = conn.place_stop_order("EURUSD", "SELL", 0.06, 1.0930)["ticket"]
            self.assertEqual(len(conn.get_trading_snapshot()[0]), 1)
            price["bid"] = 1.0929
            orders, positions = conn.get_trading_snapshot()
            self.assertEqual((orders, [(p["ticket"], p["type"], p["volume"]) for p in positions]),
                             ([], [(ticket, "SELL", 0.06)]))
            self.assertIsNone(conn.closed_position_result(ticket))
            conn.modify_sl(ticket, 1.0930)
            price["bid"] = 1.0931
            self.assertEqual(conn.get_trading_snapshot(), ([], []))
            result = conn.closed_position_result(ticket)
        self.assertEqual(result["reason"], "SL")
        self.assertAlmostEqual(result["pnl"], 0.0)

    def test_closed_paper_hedge_is_not_reported_as_a_trade_result(self):
        sessions = memory_sessions()
        db = sessions()
        for ticket, comment in ((1, "GF_HEDGE"), (2, "GF1_BUY")):
            db.add(database.Trade(ticket=ticket, symbol="EURUSD", type=database.TradeType.BUY,
                                  status=database.TradeStatus.OPEN, lot_size=0.01, entry_price=1.1,
                                  comment=comment, opened_at=datetime.utcnow()))
        db.commit(); db.close()
        agent = mon.MonitorAgent(MagicMock(_use_yfinance=True, connected=False, get_tick=lambda s: None))
        agent.log = AsyncMock()
        agent.bus = MagicMock(publish=AsyncMock())
        with patch.object(mon, "SessionLocal", sessions):
            run(agent._sync_closed_trades([]))
        self.assertEqual([c.args[0].data["ticket"] for c in agent.bus.publish.await_args_list], [2])


class ReplayTests(unittest.TestCase):
    def test_replay_refuses_to_pretend_it_simulates_the_firewall(self):
        sys.path.insert(0, os.path.join(ROOT, "backtest"))
        import replay_backtest as replay
        with patch.dict(STRATEGY, {"grid_firewall_enabled": True}):
            code = replay.main(["run", "--set", "grid_firewall_enabled=True", "--data-dir", "/nonexistent"])
            self.assertEqual(code, 2)
            self.assertTrue(STRATEGY["grid_firewall_enabled"])


if __name__ == "__main__":
    unittest.main()

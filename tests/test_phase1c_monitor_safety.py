"""
tests/test_phase1c_monitor_safety.py — استمرار المراقبة أثناء التعلم، وحدّ التحوط الذكي
====================================================================================
1. دورة التعلم (التحليل والتدريب والتأملات) لا تجمّد حلقة الخادم التي تعمل عليها المراقبة.
2. التحوط الذكي: تحوط واحد لكل سلة (رمز) في نوبة التراجع، ولا إعادة محاولة كل ثانية بعد الرفض.
لا شبكة ولا MT5: كل الأطراف الخارجية مُحاكاة، وقاعدة البيانات مؤقتة.
"""
import asyncio
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

backend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)
if root_dir not in sys.path:
    sys.path.append(root_dir)

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import agents.learning_agent as la
import agents.monitor_agent as monitor_module
from agents.monitor_agent import MonitorAgent
from backtest import replay_backtest as rb
from config import MAGIC_NUMBERS, STRATEGY
from models.database import (
    AgentReflection, Base, FSMRegime, Signal, SignalDirection, Trade, TradeStatus, TradeType,
)
from quant_core.meta_model import MetaLabelingClassifier


# ── التحوط الذكي ──────────────────────────────────────────────────────
def position(ticket, symbol="EURUSD", profit=-50.0, comment="AI_Agent"):
    return {"ticket": ticket, "profit": profit, "volume": 0.1, "type": "BUY", "symbol": symbol, "comment": comment,
            "magic": MAGIC_NUMBERS["live_engine"]}


class HedgeBroker:
    """وسيط مُحاكى. records_hedges=False يحاكي الوضع الورقي: الأمر ينجح ولا يظهر ضمن الصفقات المفتوحة."""

    def __init__(self, positions=None, rejected=(), records_hedges=True):
        self.positions = positions if positions is not None else [position(1)]
        self.rejected = set(rejected)
        self.records_hedges = records_hedges
        self.orders = []
        self.account = {"balance": 1000.0, "equity": 1000.0}

    def set_drawdown(self, pct):
        self.account["equity"] = self.account["balance"] * (1 - pct / 100)

    def get_account(self):
        return self.account

    def get_open_positions(self, symbol=None):
        return [dict(p) for p in self.positions]

    def get_tick(self, symbol):
        return {"ask": 1.1002, "bid": 1.1000}

    def get_digits(self, symbol):
        return 5

    def open_trade(self, **order):
        self.orders.append(order)
        if order["symbol"] in self.rejected:
            return {"success": False, "error": "REJECTED"}
        ticket = 100 + len(self.orders)
        if self.records_hedges:
            self.positions.append(position(ticket, order["symbol"], -1.0, order["comment"]))
        return {"success": True, "ticket": ticket}

    def close_hedges(self):
        self.positions = [p for p in self.positions if p["comment"] != "AI_Hedge"]

    def hedged_symbols(self):
        return sorted(order["symbol"] for order in self.orders)


def hedge_agent(broker):
    agent = MonitorAgent(broker)
    agent.log = AsyncMock()
    agent.bus = MagicMock(emit_dd_alert=AsyncMock())
    # ما بعد فحص التراجع خارج نطاق هذه الاختبارات
    agent._report_stalled_agents = MagicMock()
    agent._recover_mt5_if_needed = MagicMock()
    agent._evaluate_symbol_basket = MagicMock(return_value=None)
    agent._manage_position = AsyncMock(return_value=True)
    agent._heartbeat = AsyncMock()
    agent._sync_closed_trades = AsyncMock()
    return agent


class SmartHedgeLimitTests(unittest.TestCase):
    def setUp(self):
        self.clock = [1000.0]
        patcher = patch("time.monotonic", lambda: self.clock[0])
        patcher.start()
        self.addCleanup(patcher.stop)

    def cycles(self, agent, count=3, drawdown=2.7):
        """دورات مراقبة كاملة بفاصل ثانية بينها."""
        agent.mt5.set_drawdown(drawdown)

        async def go():
            for _ in range(count):
                await agent.run_cycle()
                self.clock[0] += 1.0

        asyncio.run(go())

    def pass_cooldown(self):
        self.clock[0] += STRATEGY.get("hedge_cooldown_seconds", 60) + 1

    def test_one_hedge_per_losing_basket_and_none_for_a_winning_one(self):
        broker = HedgeBroker([position(1), position(2), position(3, "GBPUSD"),
                              position(4, "USDJPY"), position(5, "AUDUSD", profit=10.0)])
        agent = hedge_agent(broker)
        self.cycles(agent, 20)
        self.pass_cooldown()
        self.cycles(agent, 20)
        self.assertEqual(broker.hedged_symbols(), ["EURUSD", "GBPUSD", "USDJPY"])

    def test_one_hedge_when_it_never_shows_among_positions(self):
        broker = HedgeBroker([position(1), position(2, "GBPUSD")], records_hedges=False)
        agent = hedge_agent(broker)
        self.cycles(agent, 20)
        self.pass_cooldown()
        self.cycles(agent, 20)
        self.assertEqual(broker.hedged_symbols(), ["EURUSD", "GBPUSD"])

    def test_open_hedge_blocks_its_own_symbol_only(self):
        broker = HedgeBroker([position(1), position(7, comment="AI_Hedge"), position(2, "GBPUSD")])
        agent = hedge_agent(broker)
        self.cycles(agent)
        broker.close_hedges()
        self.pass_cooldown()
        self.cycles(agent)
        self.assertEqual(broker.hedged_symbols(), ["GBPUSD"])

    def test_closed_hedge_is_not_replaced_while_the_basket_and_drawdown_last(self):
        broker = HedgeBroker()
        agent = hedge_agent(broker)
        self.cycles(agent)
        broker.close_hedges()
        self.pass_cooldown()
        self.cycles(agent)
        self.cycles(agent, drawdown=3.5)   # SOFT_STOP: النوبة نفسها
        self.cycles(agent)
        self.assertEqual(len(broker.orders), 1)

    def test_basket_keeps_its_identity_while_layers_change(self):
        broker = HedgeBroker()
        agent = hedge_agent(broker)
        self.cycles(agent)
        broker.close_hedges()
        broker.positions.append(position(2))                                  # طبقة جديدة
        self.pass_cooldown()
        self.cycles(agent)
        broker.positions = [p for p in broker.positions if p["ticket"] != 1]  # أُغلقت الطبقة الأولى
        self.cycles(agent)
        self.assertEqual(len(broker.orders), 1)

    def test_basket_keeps_its_identity_when_layers_change_outside_the_hedge_range(self):
        broker = HedgeBroker()
        agent = hedge_agent(broker)
        self.cycles(agent)
        broker.positions.append(position(2))                                  # طبقة فُتحت أثناء SOFT_STOP
        self.cycles(agent, drawdown=3.5)
        broker.close_hedges()
        broker.positions = [p for p in broker.positions if p["ticket"] != 1]
        self.cycles(agent, drawdown=3.5)
        self.pass_cooldown()
        self.cycles(agent)
        self.assertEqual(len(broker.orders), 1)

    def test_backtest_measures_the_cooldown_in_simulated_time(self):
        from datetime import datetime as sim_datetime
        replay = object.__new__(rb.Replay)
        replay.mon, replay.broker = monitor_module, MagicMock(sim_time=sim_datetime(2026, 1, 5))
        replay._make_agent()
        self.addCleanup(replay._sess_patch.stop)
        before = replay.agent._clock()
        replay.broker.sim_time = sim_datetime(2026, 1, 6)
        self.assertEqual(replay.agent._clock() - before, 86400.0)

    def test_a_new_basket_on_the_same_symbol_gets_its_own_hedge(self):
        broker = HedgeBroker()
        agent = hedge_agent(broker)
        self.cycles(agent)
        broker.positions = [position(50)]   # أُغلقت السلة كلها وفُتحت أخرى
        self.pass_cooldown()
        self.cycles(agent)
        self.assertEqual(len(broker.orders), 2)

    def test_momentary_empty_position_list_does_not_allow_a_second_hedge(self):
        broker = HedgeBroker()
        agent = hedge_agent(broker)
        self.cycles(agent)
        broker.close_hedges()
        held, broker.positions = broker.positions, []
        self.cycles(agent, 1)
        broker.positions = held
        self.pass_cooldown()
        self.cycles(agent)
        self.assertEqual(len(broker.orders), 1)

    def test_recovery_ends_the_episode_and_allows_one_more_after_the_cooldown(self):
        broker = HedgeBroker()
        agent = hedge_agent(broker)
        self.cycles(agent)
        broker.close_hedges()
        self.cycles(agent, drawdown=1.0)
        self.cycles(agent)                  # نوبة جديدة داخل المهلة: لا أمر
        self.assertEqual(len(broker.orders), 1)
        self.pass_cooldown()
        self.cycles(agent)
        self.assertEqual(len(broker.orders), 2)

    def test_rejected_hedge_is_retried_per_symbol_only_after_the_cooldown(self):
        broker = HedgeBroker([position(1), position(2, "GBPUSD")], rejected={"EURUSD"})
        agent = hedge_agent(broker)
        self.cycles(agent, 10)
        self.assertEqual(broker.hedged_symbols(), ["EURUSD", "GBPUSD"])
        self.pass_cooldown()
        self.cycles(agent, 10)
        self.assertEqual(broker.hedged_symbols(), ["EURUSD", "EURUSD", "GBPUSD"])


# ── دورة التعلم لا تجمّد الخادم ───────────────────────────────────────
ANALYSIS = {"total_trades": 100, "overall_win_rate": 50.0, "total_profit": 0.0, "regime_stats": {},
            "best_regime": "UNKNOWN", "worst_regime": "UNKNOWN", "high_conf_wr": 0, "excluded_unknown": 0}
def run_and_get_threads(coroutine):
    """يشغّل coroutine على حلقة هذا الخيط ويعيد (خيط الحلقة). التحقق بالخيط لا بالزمن: لا يتأثر ببطء الجهاز."""
    asyncio.run(coroutine)
    return threading.current_thread()


class LearningBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{os.path.join(self.tmp.name, 't.db')}",
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autocommit=False, autoflush=False)
        for name, value in {
            "SessionLocal": self.Session,
            "MODEL_DIR": self.tmp.name,
            "MODEL_PATH": os.path.join(self.tmp.name, "model.pkl"),
            "SCALER_PATH": os.path.join(self.tmp.name, "scaler.pkl"),
            "META_MODEL_PATH": os.path.join(self.tmp.name, "meta.pkl"),
        }.items():
            patcher = patch.object(la, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.engine.dispose)
        self.agent = la.LearningAgent()
        self.agent.log = AsyncMock()
        self.agent.bus = MagicMock(publish=AsyncMock())

    def seed(self, trades=40):
        db = self.Session()
        now = datetime.utcnow()
        for i in range(trades):
            opened = now - timedelta(hours=trades - i)
            win = i % 3 != 0
            db.add(Signal(symbol="EURUSD", direction=SignalDirection.BUY, fsm_regime=list(FSMRegime)[0],
                          buy_score=3.0 if win else 1.0, sell_score=1.0, total_weight=4.0,
                          confidence=70.0 + (i % 7), executed=True, trade_ticket=500 + i,
                          created_at=opened - timedelta(seconds=1), ema_value=1.10, rsi_value=40.0 + i % 20,
                          macd_value=0.001 * (i % 5), adx_value=20.0 + i % 10, atr_value=0.001, price=1.101))
            db.add(Trade(ticket=500 + i, symbol="EURUSD", type=TradeType.BUY, status=TradeStatus.CLOSED,
                         lot_size=0.01, entry_price=1.1, profit_usd=3.0 if win else -2.0,
                         fsm_regime=list(FSMRegime)[0], confidence=70.0, opened_at=opened,
                         closed_at=opened + timedelta(minutes=5)))
        db.commit()
        db.close()


def recorder(result):
    """بديل يسجّل الخيط الذي استُدعي عليه ويعيد result."""
    def call(*args, **kwargs):
        call.threads.append(threading.current_thread())
        return result
    call.threads = []
    return call


class LearningDoesNotFreezeTheServerTests(LearningBase):
    def assert_off_loop(self, recording, coroutine):
        loop_thread = run_and_get_threads(coroutine)
        self.assertTrue(recording.threads, "لم تُستدعَ الدالة المراقَبة")
        self.assertNotIn(loop_thread, recording.threads)

    def test_history_analysis_runs_off_the_loop(self):
        analyse = recorder({**ANALYSIS, "total_trades": 0})
        self.agent._analyze_history = analyse
        self.assert_off_loop(analyse, self.agent.run_cycle())

    def test_training_runs_off_the_loop(self):
        threads = []

        def recording_session():
            threads.append(threading.current_thread())
            return self.Session()

        recording_session.threads = threads
        with patch.object(la, "SessionLocal", recording_session):
            self.assert_off_loop(recording_session, self.agent._train_model())

    def test_cycle_reflections_run_off_the_loop(self):
        self.agent._analyze_history = lambda: {**ANALYSIS, "total_trades": 0}
        write = recorder(0)
        self.agent._write_reflections = write
        self.assert_off_loop(write, self.agent.run_cycle())

    def test_trade_closed_reflections_run_off_the_loop(self):
        write = recorder(0)
        self.agent._write_reflections = write
        message = MagicMock(data={"ticket": 1, "profit": 1.0, "regime": "X", "symbol": "EURUSD"})

        async def go():
            await self.agent._on_trade_closed_event(message)
            await asyncio.gather(*list(self.agent._reflection_jobs))

        self.assert_off_loop(write, go())

    def test_activation_gate_after_training_runs_off_the_loop(self):
        self.seed()
        original = self.agent._meta_gate_decision
        gate_threads = []

        def recording_gate(*args):
            gate_threads.append(threading.current_thread())
            return original(*args)

        self.agent._meta_gate_decision = recording_gate
        loop_thread = threading.current_thread()        # asyncio.run يشغّل الحلقة على خيط الاختبار
        asyncio.run(self.agent._train_model())
        self.assertTrue(gate_threads, "لم تُستدعَ بوابة التفعيل أثناء التدريب")
        self.assertNotIn(loop_thread, gate_threads)

    def test_close_event_does_not_wait_for_lessons_but_they_get_written(self):
        written, release = [], threading.Event()

        def blocked_writer():
            release.wait(10)          # يبقى محجوباً حتى يُفرَج عنه: لو انتظره الحدث لعلق الاختبار
            written.append(True)
            return 1

        self.agent._write_reflections = blocked_writer
        message = MagicMock(data={"ticket": 1, "profit": 1.0, "regime": "X", "symbol": "EURUSD"})

        async def go():
            await asyncio.wait_for(self.agent._on_trade_closed_event(message), 5)   # عاد والكاتب ما زال محجوباً
            self.assertEqual(written, [])
            release.set()
            await asyncio.gather(*list(self.agent._reflection_jobs))

        asyncio.run(go())
        self.assertEqual(written, [True])
        self.assertEqual(self.agent.stats["online_reflections"], 1)

    def test_restart_during_training_does_not_start_a_second_one_beside_it(self):
        running, peak, guard = [0], [0], threading.Lock()

        def fit(trained):
            with guard:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.3)
            with guard:
                running[0] -= 1
            return 0.0

        self.agent._fit_models = fit

        async def go():
            first = asyncio.create_task(self.agent._train_model())
            await asyncio.sleep(0.05)
            first.cancel()                      # إيقاف الوكيل: الخيط يواصل
            await self.agent._train_model()

        asyncio.run(go())
        self.assertEqual(peak[0], 1)

    def test_interrupted_meta_model_save_keeps_the_previous_file(self):
        path = os.path.join(self.tmp.name, "meta.pkl")
        with open(path, "wb") as handle:
            handle.write(b"previous model")

        def half_written(payload, target, *args, **kwargs):
            with open(target, "wb") as handle:
                handle.write(b"half")
            raise OSError("disk full")

        with patch("joblib.dump", half_written), self.assertRaises(OSError):
            MetaLabelingClassifier().save(path)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"previous model")

    def test_meta_model_save_waits_for_a_reader_holding_the_file(self):
        path = os.path.join(self.tmp.name, "meta.pkl")
        real_replace, failures = os.replace, [PermissionError(), PermissionError()]

        def busy_then_free(source, target):
            if failures:
                raise failures.pop()
            real_replace(source, target)

        with patch("os.replace", busy_then_free):
            MetaLabelingClassifier().save(path)
        self.assertFalse(MetaLabelingClassifier.load(path).is_fitted)

    def test_training_never_overwrites_a_link_written_while_it_was_searching(self):
        self.seed()
        db = self.Session()
        signal = db.query(Signal).filter(Signal.trade_ticket == 500).one()
        signal.trade_ticket, signal.executed, signal_id = None, False, signal.id
        db.commit()
        db.close()
        fired = []

        def execution_agent_links_first(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("UPDATE signals") and not fired:
                fired.append(True)
                other = sqlite3.connect(os.path.join(self.tmp.name, "t.db"))
                other.execute("UPDATE signals SET trade_ticket = 999, executed = 1 WHERE id = ?", (signal_id,))
                other.commit()
                other.close()

        event.listen(self.engine, "before_cursor_execute", execution_agent_links_first)
        asyncio.run(self.agent._train_model())
        db = self.Session()
        linked = db.query(Signal.trade_ticket).filter(Signal.id == signal_id).scalar()
        db.close()
        self.assertTrue(fired)
        self.assertEqual(linked, 999)

    def test_manual_and_scheduled_cycles_never_overlap(self):
        running, peak, guard = [0], [0], threading.Lock()

        def analyse():
            with guard:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.2)
            with guard:
                running[0] -= 1
            return {**ANALYSIS, "total_trades": 0}

        self.agent._analyze_history = analyse

        async def both():
            await asyncio.gather(self.agent.run_cycle(), self.agent.run_cycle())

        asyncio.run(both())
        self.assertEqual(peak[0], 1)
        self.assertEqual(self.agent.stats["iterations"], 2)

    def test_real_training_still_loads_the_model_and_assigns_it_on_the_loop_thread(self):
        self.seed()
        writers = {}

        class Watched(la.LearningAgent):
            def __setattr__(inner, name, value):
                if name in ("_model", "_scaler", "_meta_model") and value is not None:
                    writers[name] = threading.get_ident()
                super().__setattr__(name, value)

        self.agent.__class__ = Watched

        async def train():
            accuracy = await self.agent._train_model()
            return accuracy, threading.get_ident()

        accuracy, loop_thread = asyncio.run(train())
        self.assertGreater(accuracy, 0.0)
        self.assertIsNotNone(self.agent._model)
        self.assertIsNotNone(self.agent._scaler)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "model.pkl")))
        # setattr أو __dict__.update — المهم ألا يكتب خيط التدريب على كائن تقرؤه الحلقة
        self.assertTrue(all(ident == loop_thread for ident in writers.values()), writers)
        features = self.agent.build_stationary_feature_vector(3, 1, 70, 1.101, 1.1, 45, 0.001, 22, 0.001)
        self.assertTrue(0.0 <= self.agent.predict(features) <= 1.0)

    def test_concurrent_reflection_writers_do_not_duplicate_lessons(self):
        self.seed(trades=30)
        original = self.agent._build_lesson

        def slow_lesson(*args):
            time.sleep(0.01)
            return original(*args)

        self.agent._build_lesson = slow_lesson
        threads = [threading.Thread(target=self.agent._write_reflections) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        db = self.Session()
        tickets = [row[0] for row in db.query(AgentReflection.trade_ticket).all()]
        db.close()
        self.assertEqual(len(tickets), 30)
        self.assertEqual(len(set(tickets)), 30)


if __name__ == "__main__":
    unittest.main()

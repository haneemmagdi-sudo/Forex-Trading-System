"""
tests/test_phase1d_news_and_hedge.py — تحليل الأخبار خارج حلقة الخادم، وتحوط صافي السلة
====================================================================================
1. تحليل مشاعر الأخبار لا يعمل على خيط حلقة الأحداث (التي تعمل عليها المراقبة).
2. بعد أول فشل اتصال بـ Gemma لا تُعاد المحاولة حتى دورة الأخبار التالية.
3. التحوط: صافي حجم صفقات النظام لكل رمز، بعكس اتجاهه، ولسلة خاسرة في مجموعها فقط.
لا شبكة ولا MT5: كل الأطراف الخارجية مُحاكاة.
"""
import asyncio
import http.client
import os
import sys
import threading
import unittest
import urllib.error
from unittest.mock import AsyncMock, MagicMock, patch

backend_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from agents.monitor_agent import MonitorAgent
from agents.news_agent import NewsAgent
from config import MAGIC_NUMBERS
from core.news_sentiment_engine import HybridNewsSentimentEngine, logger as news_logger

MANUAL = 0


# ── الأخبار ───────────────────────────────────────────────────────────
class NewsAnalysisOffTheLoopTests(unittest.TestCase):
    def test_analysis_runs_in_another_thread_and_its_result_is_applied(self):
        agent = NewsAgent()
        item = MagicMock(headline="Fed hawkish", impact="LOW", to_dict=lambda: {})
        agent.fetcher = MagicMock(fetch_forex_news=AsyncMock(return_value=[item]),
                                  get_market_sentiment=lambda: {})
        agent.log = AsyncMock()
        agent.bus = MagicMock(publish=AsyncMock(), dispatch=AsyncMock())
        threads = []

        def analyse(news_list, symbols=None):
            threads.append(threading.current_thread())
            return {"EURUSD": "BEARISH"}, {"EURUSD": -0.5}, {"EURUSD": "HAWKISH"}

        agent.sentiment_engine = MagicMock(aggregate_symbol_sentiment=analyse)
        loop_thread = threading.current_thread()
        asyncio.run(agent.run_cycle())

        self.assertEqual(len(threads), 1)
        self.assertIsNot(threads[0], loop_thread)
        self.assertEqual(agent.get_market_sentiment(), {"EURUSD": "BEARISH"})
        self.assertNotIn("ERROR", [call.args[0] for call in agent.log.await_args_list])


HIGH_NEWS = [{"headline": f"Fed rate decision {i}", "impact": "HIGH", "related_symbols": ["EURUSD"]}
             for i in range(5)]


class GemmaUnreachableTests(unittest.TestCase):
    def engine(self):
        return HybridNewsSentimentEngine(use_finbert=False)

    def test_connection_failure_skips_gemma_until_the_next_cycle(self):
        failures = (
            urllib.error.URLError(ConnectionRefusedError()),
            TimeoutError("timed out"),
            ConnectionResetError(),
            http.client.RemoteDisconnected("closed"),
        )
        for failure in failures:
            with self.subTest(type(failure).__name__):
                engine = self.engine()
                with patch("urllib.request.urlopen", side_effect=failure) as urlopen:
                    with self.assertLogs(news_logger, level="WARNING") as logs:
                        labels, _, _ = engine.aggregate_symbol_sentiment(HIGH_NEWS)
                    self.assertEqual(urlopen.call_count, 1)
                    self.assertEqual(len(logs.records), 1)
                    self.assertIn("EURUSD", labels)          # بقية التحليل تكتمل
                    with self.assertLogs(news_logger, level="WARNING"):
                        engine.aggregate_symbol_sentiment(HIGH_NEWS)
                    self.assertEqual(urlopen.call_count, 2)  # محاولة واحدة جديدة

    def test_a_server_that_answers_badly_is_still_asked_for_every_headline(self):
        garbled = MagicMock()
        garbled.__enter__.return_value.read.return_value = b"not json"
        replies = (
            {"side_effect": urllib.error.HTTPError("http://x", 500, "error", None, None)},
            {"return_value": garbled},
        )
        for reply in replies:
            with self.subTest(list(reply)[0]):
                with patch("urllib.request.urlopen", **reply) as urlopen:
                    self.engine().aggregate_symbol_sentiment(HIGH_NEWS)
                self.assertEqual(urlopen.call_count, len(HIGH_NEWS))


# ── تحوط صافي السلة ───────────────────────────────────────────────────
def position(ticket, side, volume, profit=-1.0, symbol="EURUSD", magic=MAGIC_NUMBERS["live_engine"],
             comment="AI_Agent"):
    return {"ticket": ticket, "symbol": symbol, "type": side, "volume": volume, "profit": profit,
            "magic": magic, "comment": comment}


class NetVolumeHedgeTests(unittest.TestCase):
    def agent(self, *positions):
        broker = MagicMock()
        broker.get_open_positions.return_value = list(positions)
        broker.get_tick.return_value = {"ask": 1.1002, "bid": 1.1000}
        broker.get_digits.return_value = 5
        broker.open_trade.return_value = {"success": True, "ticket": 999}
        agent = MonitorAgent(broker)
        agent.log = AsyncMock()
        self.clock = [1000.0]
        agent._clock = lambda: self.clock[0]
        return agent

    def orders(self, *positions):
        agent = self.agent(*positions)
        asyncio.run(agent._activate_hedge({}))
        return [(c.kwargs["symbol"], c.kwargs["direction"], c.kwargs["lot"])
                for c in agent.mt5.open_trade.call_args_list]

    def test_lot_is_the_total_volume_of_the_losing_basket(self):
        self.assertEqual(self.orders(
            position(1, "BUY", 0.01), position(2, "BUY", 0.02),
            position(3, "BUY", 0.03, magic=MAGIC_NUMBERS["grid_engine"]),
        ), [("EURUSD", "SELL", 0.06)])

    def test_opposite_directions_are_netted_and_the_hedge_opposes_the_net(self):
        self.assertEqual(self.orders(position(1, "SELL", 0.10), position(2, "BUY", 0.02)),
                         [("EURUSD", "BUY", 0.08)])

    def test_balanced_basket_gets_no_hedge(self):
        self.assertEqual(self.orders(
            position(1, "BUY", 0.03), position(2, "SELL", 0.01), position(3, "SELL", 0.02)), [])

    def test_each_pair_is_computed_on_its_own(self):
        self.assertEqual(self.orders(
            position(1, "BUY", 0.01), position(2, "SELL", 0.04, symbol="GBPUSD"),
            position(3, "BUY", 0.02), position(4, "SELL", 0.03, symbol="GBPUSD"),
        ), [("EURUSD", "SELL", 0.03), ("GBPUSD", "BUY", 0.07)])

    def test_only_a_basket_losing_in_total_is_hedged(self):
        loser = position(1, "BUY", 0.01, profit=-5.0)
        self.assertEqual(self.orders(loser, position(2, "BUY", 0.02, profit=8.0)), [])
        self.assertEqual(self.orders(loser, position(2, "BUY", 0.02, profit=5.0)), [])
        self.assertEqual(self.orders(loser, position(2, "BUY", 0.02, profit=4.0)),
                         [("EURUSD", "SELL", 0.03)])

    def test_manual_positions_do_not_count(self):
        manual = position(9, "SELL", 1.0, profit=100.0, magic=MANUAL, comment="")
        self.assertEqual(self.orders(manual, position(1, "BUY", 0.02)), [("EURUSD", "SELL", 0.02)])
        self.assertEqual(self.orders(position(9, "BUY", 1.0, profit=-100.0, magic=MANUAL)), [])

    def test_manual_ticket_does_not_keep_a_closed_system_basket_alive(self):
        manual = position(9, "BUY", 0.5, magic=MANUAL)
        agent = self.agent(manual, position(1, "BUY", 0.02))
        for held in ([manual, position(1, "BUY", 0.02)], [manual], [manual, position(2, "BUY", 0.04)]):
            agent.mt5.get_open_positions.return_value = held
            agent._follow_hedged_baskets()
            asyncio.run(agent._activate_hedge({}))
            self.clock[0] += 120.0
        self.assertEqual([c.kwargs["lot"] for c in agent.mt5.open_trade.call_args_list], [0.02, 0.04])


if __name__ == "__main__":
    unittest.main()

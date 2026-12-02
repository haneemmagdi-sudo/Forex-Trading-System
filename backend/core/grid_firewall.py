"""
============================================================
grid_firewall.py — 1-هـ: شبكة التبريد + جدار الحماية، لكل زوج على حدة
============================================================
القواعد (من طلب المستخدم، الأرقام في config.STRATEGY بمفاتيح grid_fw_*):
  1. ثلاث صفقات على الأكثر للزوج في الدورة: 0.01 ثم 0.02 ثم 0.03، باتجاه واحد.
     شروط دخول التبريد هي شروط العقد الأول، مع تراجع grid_distance_pips عن آخر عقد.
  2. بعد العقد الثالث: أمر Stop معلق معاكس 0.06 على 20 pip من سعر فتحه، بلا وقف.
  3. إذا ربح التحوط 10 pip يوضع وقفه على سعر دخوله ولا يتحرك.
  4. إذا أغلقه هذا الوقف والعقد الثالث مفتوح، يوضع أمر جديد على المستوى نفسه
     بعد ابتعاد السعر عنه 5 pip.
  5. صافي الدورة (العائم + المغلق + العمولات + السواب):
     ≤ -50$ أو ≥ +5$ → تُحذف الأوامر المعلقة وتُغلق كل مراكز الزوج.
  6. إغلاق العقد الثالث وحده يحذف المعلق، وإغلاق كل صفقات الشبكة يغلق التحوط.

الحالة محفوظة في جدول grid_cycles فتبقى بعد إعادة تشغيل الخادم.
كل الدوال متزامنة وتُرجع رسائل (مستوى، نص) يسجلها الوكيل المستدعي.
الصفقات اليدوية (magic خارج MAGIC_NUMBERS، أو تعليق TA_MANUAL) خارج هذه الإدارة.
"""
import json
import re
import time
from datetime import datetime
from typing import List, Optional, Tuple

from loguru import logger

from config import STRATEGY, MAGIC_NUMBERS
from core.mt5_connector import MT5Connector

HEDGE_COMMENT = "GF_HEDGE"
_HEDGE_PREFIXES = (HEDGE_COMMENT, "AI_Hedge")   # AI_Hedge: تحوط 1-د المفتوح قبل الترقية
_MANUAL_PREFIX = "TA_MANUAL"
_MISSING_CYCLES = 3      # دورات انتظار قبل اعتبار الأمر المعلق المختفي محذوفاً
_HISTORY_CYCLES = 5      # دورات انتظار سجل الإغلاق قبل إنهاء الدورة بآخر قيمة مرئية
Events = List[Tuple[str, str]]


def enabled() -> bool:
    return bool(STRATEGY.get("grid_firewall_enabled", False))


def is_hedge(pos: dict) -> bool:
    return str(pos.get("comment") or "").startswith(_HEDGE_PREFIXES)


def is_grid_managed(pos: dict) -> bool:
    """مركز تديره هذه الوحدة: من النظام وليس تنفيذاً يدوياً."""
    return (pos.get("magic") in set(MAGIC_NUMBERS.values())
            and not str(pos.get("comment") or "").startswith(_MANUAL_PREFIX))


def _is_hedge_order(order: dict) -> bool:
    # النظام لا يضع أوامر معلقة غير التحوط، فيكفي magic ونوع الأمر ولو غيّر الوسيط التعليق
    return (order.get("magic") in set(MAGIC_NUMBERS.values())
            and order.get("type") in ("BUY_STOP", "SELL_STOP"))


def _comment_level(comment) -> Optional[int]:
    match = re.match(r"GF([1-9])_", str(comment or ""))
    return int(match.group(1)) if match else None


def _new_state() -> dict:
    return {
        "direction": None,
        "positions": {},          # تذكرة → {role, level, gf, pnl, open}
        "realized": {},           # تذكرة → {pnl, final}
        "max_level": 0,
        "pending": None,          # تذكرة الأمر المعلق المتابَع
        "pending_missing": 0,
        "halted": False,          # أُغلق التحوط بغير وقفه: لا يُعاد وضعه في هذه الدورة
        "closing_cycles": 0,
        "next_order_at": 0.0,
        "warned_at": 0.0,
        "noted": [],
    }


class GridFirewall:
    """منطق الشبكة وجدار الحماية. لا يحتفظ بحالة في الذاكرة: المصدر جدول grid_cycles."""

    def __init__(self, mt5: MT5Connector, session_factory=None, clock=time.time):
        self.mt5 = mt5
        self._session_factory = session_factory
        self._clock = clock
        self._failed: set = set()   # تذاكر سُجل فشل إغلاقها/حذفها (لا يتكرر السطر كل ثانية)

    # ── التخزين ──────────────────────────────────────────────────────
    def _session(self):
        if self._session_factory is not None:
            return self._session_factory()
        from models.database import SessionLocal
        return SessionLocal()

    def _load_cycles(self) -> dict:
        from models.database import GridCycle
        db = self._session()
        try:
            rows = db.query(GridCycle).filter(GridCycle.status != "CLOSED").order_by(GridCycle.id).all()
            return {r.symbol: {"id": r.id, "symbol": r.symbol, "status": r.status,
                               "reason": r.close_reason, "state": {**_new_state(), **json.loads(r.state or "{}")}}
                    for r in rows}
        finally:
            db.close()

    def _save(self, cycle: dict):
        from models.database import GridCycle
        db = self._session()
        try:
            row = db.query(GridCycle).filter(GridCycle.id == cycle["id"]).first() if cycle["id"] else None
            if row is None:
                row = GridCycle(symbol=cycle["symbol"])
                db.add(row)
            row.status = cycle["status"]
            row.close_reason = cycle["reason"]
            row.state = json.dumps(cycle["state"], ensure_ascii=False)
            row.net_usd = round(self._net(cycle["state"]), 2)
            if cycle["status"] == "CLOSED" and row.closed_at is None:
                row.closed_at = datetime.utcnow()
            db.commit()
            cycle["id"] = row.id
        finally:
            db.close()

    # ── قواعد الدخول ─────────────────────────────────────────────────
    def entry_check(self, symbol: str, direction: str, positions: list):
        """(مسموح، رقم العقد 1..3 أو None، سبب الرفض)."""
        cycle = self._load_cycles().get(symbol)
        if cycle and cycle["status"] == "CLOSING":
            return False, None, f"⏳ سلة {symbol} قيد الإغلاق"
        basket = [p for p in positions if p.get("symbol") == symbol and is_grid_managed(p)]
        grid = [p for p in basket if not is_hedge(p)]
        if basket and not grid:
            return False, None, f"⏳ تحوط {symbol} ما زال مفتوحاً بلا صفقات شبكة"
        if any(p.get("type") != direction for p in grid):
            return False, None, f"⛔ {symbol} فيه سلة بالاتجاه المعاكس: لا تُفتح سلة {direction}"
        opened = max(len(grid), cycle["state"]["max_level"] if cycle else 0)
        if opened >= len(STRATEGY["grid_fw_lots"]):
            return False, None, f"⛔ سلة {symbol} بلغت {len(STRATEGY['grid_fw_lots'])} عقود في هذه الدورة"
        return True, opened + 1, ""

    def entry_order(self, symbol: str, direction: str, level: int, price: float) -> dict:
        """اللوت ووقف الطوارئ والتعليق لعقد الشبكة رقم level."""
        pip = MT5Connector.get_pip_size(symbol)
        distance = STRATEGY["grid_fw_emergency_sl_pips"] * pip
        stop = price - distance if direction == "BUY" else price + distance
        return {
            "lot_override": STRATEGY["grid_fw_lots"][level - 1],
            "stop_loss": round(stop, self.mt5.get_digits(symbol)),
            "order_comment": f"GF{level}_{direction}",
        }

    # ── الدورة ───────────────────────────────────────────────────────
    def run(self, symbol: Optional[str] = None) -> Events:
        """خطوة إدارة لكل زوج (أو لزوج واحد). لا تفعل شيئاً إن تعذّرت قراءة MT5 أو قاعدة البيانات."""
        events: Events = []
        snapshot = self.mt5.get_trading_snapshot()
        if snapshot is None:
            return events
        orders, positions = snapshot
        positions = [p for p in positions if is_grid_managed(p)]
        orders = [o for o in orders if _is_hedge_order(o)]
        try:
            cycles = self._load_cycles()
        except Exception as e:
            logger.error(f"❌ [GridFirewall] تعذّرت قراءة grid_cycles: {e}")
            return events
        symbols = {p["symbol"] for p in positions} | {o["symbol"] for o in orders} | set(cycles)
        if symbol is not None:
            symbols &= {symbol}
        for sym in sorted(symbols):
            try:
                self._run_symbol(sym, cycles.get(sym),
                                 [p for p in positions if p["symbol"] == sym],
                                 [o for o in orders if o["symbol"] == sym], events)
            except Exception as e:
                logger.exception(f"[GridFirewall] {sym}: {e}")
                events.append(("ERROR", f"❌ خطأ في إدارة سلة {sym}: {e}"))
        return events

    def _run_symbol(self, symbol, cycle, positions, orders, events: Events):
        if cycle is None:
            if all(is_hedge(p) for p in positions):
                # لا صفقات شبكة: أمر أو تحوط يتيم
                self._close_all(symbol, positions, orders, "Orphan", events)
                return
            cycle = {"id": None, "symbol": symbol, "status": "ACTIVE", "reason": None, "state": _new_state()}
        state = cycle["state"]
        before = json.dumps([cycle["status"], state], sort_keys=True)

        self._track(state, positions)
        self._resolve_closed(symbol, cycle, positions, events)
        net = self._net(state)

        if cycle["status"] == "ACTIVE":
            if not any(state["positions"][str(p["ticket"])]["role"] == "grid" for p in positions):
                self._start_closing(cycle, "Grid_Closed", "INFO",
                                    f"📕 {symbol}: أُغلقت كل صفقات الشبكة — يُغلق التحوط ويُحذف المعلق", events)
            elif net <= -STRATEGY["grid_fw_max_loss_usd"]:
                self._start_closing(cycle, "Max_Loss", "WARNING",
                                    f"🛑 {symbol}: صافي السلة {net:.2f}$ بلغ حد الخسارة "
                                    f"-{STRATEGY['grid_fw_max_loss_usd']:.0f}$ — إغلاق الزوج", events)
            elif net >= STRATEGY["grid_fw_profit_target_usd"]:
                self._start_closing(cycle, "Target", "SUCCESS",
                                    f"🏆 {symbol}: صافي السلة +{net:.2f}$ بلغ الهدف "
                                    f"{STRATEGY['grid_fw_profit_target_usd']:.0f}$ — إغلاق الزوج", events)

        if cycle["status"] == "CLOSING":
            if positions or orders:
                state["closing_cycles"] = 0
                self._close_all(symbol, positions, orders, cycle["reason"], events)
            else:
                state["closing_cycles"] += 1
                waiting = any(not r["final"] for r in state["realized"].values())
                if not waiting or state["closing_cycles"] >= _HISTORY_CYCLES:
                    cycle["status"] = "CLOSED"
                    events.append(("INFO", f"✅ {symbol}: انتهت دورة السلة ({cycle['reason']}) | الصافي {net:+.2f}$"
                                   + (" (قيمة غير مؤكدة: السجل لم يظهر)" if waiting else "")))
        else:
            self._manage_hedge(symbol, cycle, positions, orders, events)

        if cycle["id"] is None or json.dumps([cycle["status"], state], sort_keys=True) != before:
            self._save(cycle)

    # ── تتبع المراكز والصافي ─────────────────────────────────────────
    def _track(self, state: dict, positions: list):
        for pos in sorted(positions, key=lambda p: (p.get("open_time", ""), p["ticket"])):
            key = str(pos["ticket"])
            info = state["positions"].get(key)
            if info is None:
                if is_hedge(pos) or pos["ticket"] == state["pending"]:
                    info = {"role": "hedge", "level": None, "gf": False}
                else:
                    level = _comment_level(pos.get("comment")) or self._saved_level(pos["ticket"])
                    grid_count = sum(1 for i in state["positions"].values() if i["role"] == "grid")
                    info = {"role": "grid", "level": level or grid_count + 1, "gf": level is not None}
                    state["max_level"] = max(state["max_level"], info["level"])
                    state["direction"] = state["direction"] or pos["type"]
                state["positions"][key] = info
            info["pnl"] = round(float(pos.get("profit", 0.0)) + float(pos.get("swap", 0.0) or 0.0)
                                + self.mt5.position_commission(pos["ticket"]), 2)
            info["open"] = True
            state["realized"].pop(key, None)

    def _saved_level(self, ticket: int) -> Optional[int]:
        """رقم العقد من سجل الصفقة المحفوظ عند فتحها، إن غيّر الوسيط تعليق المركز."""
        from models.database import Trade
        db = self._session()
        try:
            trade = db.query(Trade).filter(Trade.ticket == ticket).first()
            return _comment_level(trade.comment) if trade else None
        finally:
            db.close()

    def _resolve_closed(self, symbol: str, cycle: dict, positions: list, events: Events):
        state = cycle["state"]
        open_keys = {str(p["ticket"]) for p in positions}
        for key, info in state["positions"].items():
            if key in open_keys:
                continue
            info["open"] = False
            done = state["realized"].get(key)
            if done and done["final"]:
                continue
            result = self.mt5.closed_position_result(int(key))
            if result is None:
                state["realized"][key] = {"pnl": info.get("pnl", 0.0), "final": False}
                continue
            pnl = result["pnl"] if result["pnl"] is not None else info.get("pnl", 0.0)
            state["realized"][key] = {"pnl": round(pnl, 2), "final": True}
            if info["role"] == "hedge" and cycle["status"] == "ACTIVE":
                self._on_hedge_closed(symbol, state, key, result["reason"], pnl, events)

    def _on_hedge_closed(self, symbol, state, key, reason, pnl, events: Events):
        if reason == "SL":
            events.append(("INFO", f"🛡️ {symbol}: أغلق وقفُ الدخول التحوطَ #{key} ({pnl:+.2f}$) — "
                                   f"يُعاد وضع المعلق ما دام العقد الثالث مفتوحاً"))
        else:
            state["halted"] = True
            events.append(("WARNING", f"⚠️ {symbol}: أُغلق التحوط #{key} بغير وقف الدخول ({pnl:+.2f}$) — "
                                      f"لن يُعاد وضعه في هذه الدورة"))

    @staticmethod
    def _net(state: dict) -> float:
        floating = sum(i.get("pnl", 0.0) for i in state["positions"].values() if i.get("open"))
        return floating + sum(r["pnl"] for r in state["realized"].values())

    # ── الإغلاق ──────────────────────────────────────────────────────
    def _start_closing(self, cycle, reason, level, text, events: Events):
        cycle["status"], cycle["reason"] = "CLOSING", reason
        events.append((level, text))

    def _close_all(self, symbol, positions, orders, reason, events: Events):
        """المعلق أولاً ثم المراكز. ما يفشل يُعاد في الدورة التالية."""
        for order in orders:
            self._report_failure(self.mt5.cancel_order(order["ticket"]), order["ticket"],
                                 f"❌ {symbol}: لم يُحذف الأمر المعلق #{order['ticket']} — تُعاد المحاولة", events)
        for pos in positions:
            self._report_failure(self.mt5.close_position(pos["ticket"], comment=f"GF_{reason}"), pos["ticket"],
                                 f"❌ {symbol}: لم يُغلق المركز #{pos['ticket']} — تُعاد المحاولة", events)

    def _report_failure(self, ok: bool, key, text: str, events: Events):
        if ok:
            self._failed.discard(key)
        elif key not in self._failed:
            self._failed.add(key)
            events.append(("ERROR", text))

    # ── جدار الحماية ─────────────────────────────────────────────────
    def _manage_hedge(self, symbol, cycle, positions, orders, events: Events):
        state = cycle["state"]
        now = self._clock()
        pip = MT5Connector.get_pip_size(symbol)
        eps = pip * 1e-6
        hedges = [p for p in positions if state["positions"][str(p["ticket"])]["role"] == "hedge"]
        third_level = len(STRATEGY["grid_fw_lots"])
        third = next((p for p in positions
                      if (i := state["positions"][str(p["ticket"])])["role"] == "grid"
                      and i["gf"] and i["level"] == third_level), None)

        if state["pending"] and any(p["ticket"] == state["pending"] for p in hedges):
            events.append(("WARNING", f"🛡️ {symbol}: تفعّل التحوط #{state['pending']}"))
            state["pending"], state["pending_missing"] = None, 0

        if hedges:
            for order in orders:          # لا معلق بجانب تحوط مفتوح
                self.mt5.cancel_order(order["ticket"])
            self._manage_open_hedges(symbol, state, hedges, now, pip, eps, events)
            return

        if third is None or state["halted"]:
            for order in orders:
                if self.mt5.cancel_order(order["ticket"]):
                    events.append(("INFO", f"🗑️ {symbol}: حُذف أمر التحوط المعلق #{order['ticket']}"))
            state["pending"], state["pending_missing"] = None, 0
            return

        if orders:
            keep = next((o for o in orders if o["ticket"] == state["pending"]), orders[0])
            for order in orders:
                if order["ticket"] != keep["ticket"]:
                    self.mt5.cancel_order(order["ticket"])
            state["pending"], state["pending_missing"] = keep["ticket"], 0
            return

        # تحوط أُغلق ولم يظهر سببه في السجل بعد: لا يُقرَّر شيء قبل معرفته
        unknown = [k for k, i in state["positions"].items()
                   if i["role"] == "hedge" and not i["open"] and not state["realized"].get(k, {}).get("final")]
        if unknown:
            note = f"hist{unknown[0]}"
            if note not in state["noted"]:
                state["noted"].append(note)
                events.append(("WARNING", f"⏳ {symbol}: التحوط #{unknown[0]} أُغلق ولم يظهر سبب إغلاقه في السجل بعد"))
            return

        if state["pending"]:
            # المعلق المتابَع اختفى: ربما تفعّل ولم يظهر مركزه بعد، أو تفعّل وأُغلق، أو حُذف
            result = self.mt5.closed_position_result(state["pending"])
            if result is not None:
                key = str(state["pending"])
                pnl = result["pnl"] or 0.0
                state["positions"][key] = {"role": "hedge", "level": None, "gf": False, "pnl": pnl, "open": False}
                state["realized"][key] = {"pnl": round(pnl, 2), "final": True}
                state["pending"], state["pending_missing"] = None, 0
                self._on_hedge_closed(symbol, state, key, result["reason"], pnl, events)
                return
            state["pending_missing"] += 1
            if state["pending_missing"] < _MISSING_CYCLES:
                return
            events.append(("WARNING", f"⚠️ {symbol}: اختفى أمر التحوط المعلق #{state['pending']} دون أن يتفعّل"))
            state["pending"], state["pending_missing"] = None, 0

        self._place_pending(symbol, state, third, now, pip, eps, events)

    def _manage_open_hedges(self, symbol, state, hedges, now, pip, eps, events: Events):
        tick = self.mt5.get_tick(symbol)
        unprotected = []
        for hedge in hedges:
            if hedge.get("sl"):
                continue          # الوقف وُضع (أو وضعه المستخدم): لا يُحرَّك
            sell = hedge["type"] == "SELL"
            gain = ((hedge["open_price"] - tick["ask"]) if sell else (tick["bid"] - hedge["open_price"])) if tick else 0.0
            if tick and gain + eps >= STRATEGY["grid_fw_hedge_breakeven_pips"] * pip:
                stop = round(hedge["open_price"], self.mt5.get_digits(symbol))
                done = self.mt5.modify_sl(hedge["ticket"], stop)
                self._report_failure(done, ("sl", hedge["ticket"]),
                                     f"❌ {symbol}: رُفض وضع وقف التحوط #{hedge['ticket']} — تُعاد المحاولة", events)
                if done:
                    events.append(("INFO", f"🎯 {symbol}: وقف التحوط #{hedge['ticket']} على سعر دخوله {stop}"))
                    continue
            unprotected.append(hedge)
        if unprotected and now - state["warned_at"] >= STRATEGY.get("grid_fw_warn_seconds", 600):
            state["warned_at"] = now
            events.append(("WARNING",
                f"⚠️ {symbol}: التحوط مفتوح بلا وقف وصافي السلة {self._net(state):+.2f}$. ما دام حجمه يعادل "
                f"صفقات الشبكة فالصافي شبه ثابت ولا يبلغ حد الخسارة ولا الهدف — القرار لك"))

    def _place_pending(self, symbol, state, third, now, pip, eps, events: Events):
        if now < state["next_order_at"]:
            return
        tick = self.mt5.get_tick(symbol)
        if not tick:
            return
        hedge_dir = "SELL" if third["type"] == "BUY" else "BUY"
        distance = STRATEGY["grid_fw_hedge_distance_pips"] * pip
        level = third["open_price"] - distance if hedge_dir == "SELL" else third["open_price"] + distance
        level = round(level, self.mt5.get_digits(symbol))
        gap = (tick["bid"] - level) if hedge_dir == "SELL" else (level - tick["ask"])
        note = f"wait{third['ticket']}"
        if gap + eps < STRATEGY["grid_fw_hedge_rearm_pips"] * pip:
            if note not in state["noted"]:
                state["noted"].append(note)
                events.append(("INFO", f"⏳ {symbol}: أمر التحوط عند {level} ينتظر ابتعاد السعر عنه "
                                       f"{STRATEGY['grid_fw_hedge_rearm_pips']:.0f} pip"))
            return
        result = self.mt5.place_stop_order(symbol, hedge_dir, STRATEGY["grid_fw_hedge_lot"], level, HEDGE_COMMENT)
        if result.get("success"):
            state["pending"], state["pending_missing"] = result["ticket"], 0
            state["noted"] = [n for n in state["noted"] if n != note]
            events.append(("INFO", f"🧱 {symbol}: وُضع {hedge_dir} STOP "
                                   f"{STRATEGY['grid_fw_hedge_lot']} عند {level} #{result['ticket']}"))
        else:
            state["next_order_at"] = now + STRATEGY.get("grid_fw_retry_seconds", 10)
            failure = f"err{third['ticket']}:{result.get('error')}"
            if failure not in state["noted"]:   # السبب نفسه (سوق مغلق مثلاً) يُسجل مرة واحدة
                state["noted"].append(failure)
                events.append(("ERROR", f"❌ {symbol}: لم يُوضع أمر التحوط عند {level}: {result.get('error')}"))

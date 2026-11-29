import React, { useState, useEffect } from 'react';
import { TradingAgentsResult } from './types';
import { BACKEND_URL, useApiData, type Features } from '../../utils/useBackend';
import { authHeaders } from '../../utils/auth';

// رموز شائعة للوصول السريع
const QUICK_SYMBOLS = [
  { label: 'EUR/USD', symbol: 'EURUSD', type: 'forex', icon: '💶' },
  { label: 'GBP/USD', symbol: 'GBPUSD', type: 'forex', icon: '💷' },
  { label: 'USD/JPY', symbol: 'USDJPY', type: 'forex', icon: '💴' },
  { label: 'Gold (XAU)', symbol: 'XAUUSD', type: 'forex', icon: '🪙' },
  { label: 'Bitcoin', symbol: 'BTCUSD', type: 'crypto', icon: '₿' },
  { label: 'Ethereum', symbol: 'ETHUSD', type: 'crypto', icon: 'Ξ' },
  { label: 'Apple', symbol: 'AAPL', type: 'stock', icon: '🍎' },
  { label: 'Nvidia', symbol: 'NVDA', type: 'stock', icon: '🟢' },
  { label: 'S&P 500', symbol: 'SPY', type: 'index', icon: '📈' },
];

// تحليل بلا بيانات سوق (يشمل سجلات قديمة حُفظت بسعر صفر)
const lacksData = (r: TradingAgentsResult) => r.data_available === false || r.current_price === 0;

export default function TradingAgentsPage() {
  const [symbol, setSymbol] = useState('EURUSD');
  const [assetType, setAssetType] = useState('auto');
  const [tradeDate, setTradeDate] = useState(() => new Date().toISOString().split('T')[0]);
  const [llmProvider, setLlmProvider] = useState('auto');
  const [debateRounds, setDebateRounds] = useState(1);
  const [activeTab, setActiveTab] = useState<'debate' | 'risk' | 'analysts' | 'history'>('debate');

  // حالات التنفيذ
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TradingAgentsResult | null>(null);
  const [history, setHistory] = useState<TradingAgentsResult[]>([]);

  // حالة موافقة المستخدم لتنفيذ MT5 (Human-in-the-Loop)
  const [showApprovalModal, setShowApprovalModal] = useState(false);
  const [customLot, setCustomLot] = useState('0.01');
  const [customSl, setCustomSl] = useState('');
  const [customTp, setCustomTp] = useState('');
  const [executingOnMt5, setExecutingOnMt5] = useState(false);
  const [executionResult, setExecutionResult] = useState<{
    success: boolean;
    ticket?: number;
    price?: number;
    lot?: number;
    sl?: number;
    tp?: number;
    mode?: 'PAPER' | 'LIVE';
    error?: string;
  } | null>(null);

  const { data: features } = useApiData<Features>('/api/features', 30_000);
  const paperMode = Boolean(features?.paper_mode);
  const noData = result !== null && lacksData(result);
  const action = result === null || noData ? 'HOLD' : result.decision.action;
  const hasStop = Number(result?.decision.suggested_sl) > 0;
  const canExecute = action !== 'HOLD' && hasStop && Boolean(features?.tradingagents_execution);

  // عرض تحليل (جديد أو من الأرشيف) مع ضبط حقول الأمر عليه هو، لا على سابقه
  const selectResult = (next: TradingAgentsResult) => {
    setResult(next);
    setShowApprovalModal(false);
    setCustomLot(String(next.decision.recommended_lot || '0.01'));
    setCustomSl(String(next.decision.suggested_sl || ''));
    setCustomTp(String(next.decision.suggested_tp || ''));
  };

  // جلب سجل التحليلات السابقة
  const fetchHistory = async () => {
    try {
      const res = await fetch(`${BACKEND_URL}/api/tradingagents/history`);
      const data = await res.json();
      if (data.success && Array.isArray(data.history)) {
        setHistory(data.history);
      }
    } catch (err) {
      console.warn('Failed to fetch history:', err);
    }
  };

  useEffect(() => {
    fetchHistory();
  }, []);

  // تشغيل التحليل والمناظرة
  const handleAnalyze = async () => {
    if (!symbol.trim()) return;
    setLoading(true);
    setError(null);
    setExecutionResult(null);
    setShowApprovalModal(false);

    try {
      const res = await fetch(`${BACKEND_URL}/api/tradingagents/analyze`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({
          symbol: symbol.trim(),
          trade_date: tradeDate,
          asset_type: assetType,
          llm_provider: llmProvider,
          max_debate_rounds: Number(debateRounds),
        }),
      });

      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.detail || data.error || 'فشل تشغيل تحليل TradingAgents');
      }

      selectResult(data.result);
      fetchHistory();
    } catch (err: any) {
      setError(err.message || 'حدث خطأ أثناء معالجة الطلب');
    } finally {
      setLoading(false);
    }
  };

  // تأكيد موافقة المستخدم على تنفيذ الأمر في MT5
  const handleExecuteApproval = async () => {
    if (!result) return;
    setExecutingOnMt5(true);
    setExecutionResult(null);

    try {
      const res = await fetch(`${BACKEND_URL}/api/tradingagents/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({
          symbol: result.mt5_symbol || result.ticker,
          direction: result.decision.action,
          lot_size: parseFloat(customLot) || 0.01,
          sl: customSl ? parseFloat(customSl) : null,
          tp: customTp ? parseFloat(customTp) : null,
          user_confirmed: true,
          run_id: result.run_id,
        }),
      });

      const data = await res.json();
      if (!res.ok || !data.success) {
        setExecutionResult({
          success: false,
          error: (typeof data.detail === 'string' && data.detail) || data.error || 'فشل تنفيذ الأمر',
        });
      } else {
        setExecutionResult({
          success: true,
          ticket: data.ticket,
          price: data.price,
          lot: data.lot_size,
          sl: data.sl,
          tp: data.tp,
          mode: data.mode,
        });
        setShowApprovalModal(false);
      }
    } catch (err: any) {
      setExecutionResult({
        success: false,
        error: err.message || 'حدث خطأ في الاتصال بالخادم',
      });
    } finally {
      setExecutingOnMt5(false);
    }
  };

  return (
    <div className="space-y-6 text-ink p-2 md:p-6" dir="rtl">
      
      {/* ── العنوان والشعار ────────────────────────────────────────── */}
      <div className="bg-gradient-to-r from-purple-100/80 via-white to-orange-100/80 border border-purple-500/30 rounded-2xl p-6 shadow-2xl relative overflow-hidden backdrop-blur-xl">
        <div className="absolute top-0 left-0 right-0 h-[2px] bg-gradient-to-r from-transparent via-purple-400 to-transparent" />
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center gap-3">
              <span className="text-3xl p-2 bg-purple-500/20 rounded-xl border border-purple-400/30 shadow-inner">🏛️</span>
              <div>
                <h1 className="text-2xl font-black text-primary">
                  شركة تداول TradingAgents (Tauric Research)
                </h1>
                <p className="text-xs md:text-sm text-purple-700/80">
                  إطار عمل ذكاء اصطناعي متعدد الوكلاء مبني فوق LangGraph يحاكي طاقم استثماري متكامل دون استشراف للمستقبل
                </p>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center gap-2 bg-emerald-500/10 border border-emerald-500/30 px-3 py-1.5 rounded-xl text-xs text-emerald-700 font-medium shadow-sm">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
              <span>🛡️ حماية Anti-Lookahead مفعلة</span>
            </div>
            <div className="inline-flex items-center gap-2 bg-amber-500/10 border border-amber-500/30 px-3 py-1.5 rounded-xl text-xs text-amber-700 font-medium">
              <span>👤 موافقة المستخدم مطلوبة للتنفيذ</span>
            </div>
          </div>
        </div>
      </div>

      {/* ── شريط الإدخال والتحكم ──────────────────────────────────── */}
      <div className="bg-white border border-purple-500/20 rounded-2xl p-5 shadow-xl backdrop-blur-md space-y-4">
        
        {/* أزرار سريعة للأصول الشائعة */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-muted ml-2">أصول سريعة:</span>
          {QUICK_SYMBOLS.map((item) => (
            <button
              key={item.symbol}
              onClick={() => {
                setSymbol(item.symbol);
                setAssetType(item.type);
              }}
              className={`px-3 py-1 rounded-xl text-xs font-medium transition-all flex items-center gap-1.5 border ${
                symbol === item.symbol
                  ? 'bg-purple-600 text-white border-purple-400 shadow-md  scale-105'
                  : 'bg-surface-soft/70 text-ink border-outline hover:border-purple-400/50 hover:bg-white'
              }`}
            >
              <span>{item.icon}</span>
              <span>{item.label}</span>
            </button>
          ))}
        </div>

        {/* حقول الإدخال والاختيار */}
        <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
          
          {/* اسم الأصل / الرمز */}
          <div className="md:col-span-2 space-y-1">
            <label className="text-xs font-semibold text-purple-700">رمز الأصل المالي (سهم / عملات / كريبتو / مؤشر)</label>
            <div className="relative">
              <input
                type="text"
                value={symbol}
                onChange={(e) => setSymbol(e.target.value.toUpperCase())}
                placeholder="مثال: EURUSD, AAPL, BTCUSD, SPY"
                className="w-full bg-surface-soft/85 border border-outline-strong rounded-xl px-4 py-2.5 text-ink font-mono uppercase focus:border-purple-400 focus:outline-none transition-all placeholder-faint shadow-inner"
              />
            </div>
          </div>

          {/* فئة الأصل */}
          <div className="space-y-1">
            <label className="text-xs font-semibold text-purple-700">فئة الأصل</label>
            <select
              value={assetType}
              onChange={(e) => setAssetType(e.target.value)}
              className="w-full bg-surface-soft/85 border border-outline-strong rounded-xl px-3 py-2.5 text-ink text-sm focus:border-purple-400 focus:outline-none transition-all"
            >
              <option value="auto">تلقائي (Auto-Detect)</option>
              <option value="forex">فوركس (Forex)</option>
              <option value="stock">أسهم (Stocks)</option>
              <option value="crypto">عملات رقمية (Crypto)</option>
              <option value="index">مؤشرات مالية (Index)</option>
            </select>
          </div>

          {/* تاريخ التداول (Anti-Lookahead) */}
          <div className="space-y-1">
            <label className="text-xs font-semibold text-purple-700">تاريخ التحليل (قفل البيانات)</label>
            <input
              type="date"
              value={tradeDate}
              max={new Date().toISOString().split('T')[0]}
              onChange={(e) => setTradeDate(e.target.value)}
              className="w-full bg-surface-soft/85 border border-outline-strong rounded-xl px-3 py-2 text-ink text-sm focus:border-purple-400 focus:outline-none transition-all"
            />
          </div>

          {/* زر تشغيل التحليل */}
          <div className="space-y-1 flex flex-col justify-end">
            <button
              onClick={handleAnalyze}
              disabled={loading}
              className={`w-full py-2.5 px-4 rounded-xl font-bold text-sm shadow-lg transition-all flex items-center justify-center gap-2 ${
                loading
                  ? 'bg-purple-100/60 text-purple-700 cursor-wait border border-purple-500/30'
                  : 'bg-gradient-to-r from-purple-600 to-pink-600 hover:from-purple-500 hover:to-pink-500 text-white  hover:scale-[1.02] active:scale-95'
              }`}
            >
              {loading ? (
                <>
                  <span className="w-4 h-4 border-2 border-outline-strong border-t-white rounded-full animate-spin" />
                  <span>انعقاد المجلس والوكلاء...</span>
                </>
              ) : (
                <>
                  <span>🚀</span>
                  <span>بدء التحليل المؤسسي</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* إعدادات متقدمة اختيارية */}
        <div className="flex flex-wrap items-center gap-4 pt-2 border-t border-outline text-xs text-muted">
          <div className="flex items-center gap-2">
            <span>مزود الذكاء الاصطناعي:</span>
            <select
              value={llmProvider}
              onChange={(e) => setLlmProvider(e.target.value)}
              className="bg-surface-soft/70 border border-outline rounded-lg px-2 py-1 text-xs text-ink focus:outline-none"
            >
              <option value="auto">تلقائي (Gemini / OpenAI / Groq)</option>
              <option value="google">Google Gemini</option>
              <option value="openai">OpenAI</option>
            </select>
          </div>

          <div className="flex items-center gap-2">
            <span>جولات المناظرة بين الباحثين:</span>
            <select
              value={debateRounds}
              onChange={(e) => setDebateRounds(Number(e.target.value))}
              className="bg-surface-soft/70 border border-outline rounded-lg px-2 py-1 text-xs text-ink focus:outline-none"
            >
              <option value={1}>جولة واحدة (سريع)</option>
              <option value={2}>جولتان (متعمق)</option>
              <option value={3}>3 جولات (شامل)</option>
            </select>
          </div>

          <div className="mr-auto text-purple-700/80 text-[11px]">
            * النظام لا ينفذ أوامر تلقائياً؛ يمكنك مراجعة النتيجة ثم الضغط على زر الموافقة اليدوية للتنفيذ في MT5.
          </div>
        </div>
      </div>

      {/* رسالة الخطأ إن وُجدت */}
      {error && (
        <div className="bg-red-500/10 border border-red-500/30 rounded-xl p-4 text-red-700 text-sm flex items-center gap-3">
          <span className="text-xl">⚠️</span>
          <div>
            <div className="font-bold">تنبيه أثناء معالجة التحليل:</div>
            <div>{error}</div>
          </div>
        </div>
      )}

      {/* إشعار نتيجة التنفيذ على MT5 إن وُجدت */}
      {executionResult && (
        <div
          className={`border rounded-xl p-4 text-sm flex items-center justify-between gap-4 transition-all ${
            !executionResult.success
              ? 'bg-red-100/70 border-red-500/40 text-red-700'
              : executionResult.mode === 'PAPER'
              ? 'bg-amber-100/70 border-amber-500/40 text-amber-800'
              : 'bg-emerald-100/70 border-emerald-500/40 text-emerald-700'
          }`}
        >
          <div className="flex items-center gap-3">
            <span className="text-2xl">{!executionResult.success ? '❌' : executionResult.mode === 'PAPER' ? '📝' : '✅'}</span>
            <div>
              <div className="font-bold text-base">
                {!executionResult.success
                  ? 'لم يُنفَّذ الأمر'
                  : executionResult.mode === 'PAPER'
                  ? 'صفقة ورقية (محاكاة): لم يُرسل أي أمر إلى MetaTrader 5'
                  : 'تم تنفيذ الأمر على MetaTrader 5'}
              </div>
              <div className="text-xs opacity-90">
                {executionResult.error}
                {executionResult.ticket && `رقم التذكرة (Ticket): #${executionResult.ticket}`}
                {executionResult.price && ` | السعر: ${executionResult.price}`}
                {executionResult.lot && ` | الحجم: ${executionResult.lot}`}
                {executionResult.sl ? ` | SL: ${executionResult.sl}` : ''}
                {executionResult.tp ? ` | TP: ${executionResult.tp}` : ''}
              </div>
            </div>
          </div>
          <button
            onClick={() => setExecutionResult(null)}
            className="text-xs px-2.5 py-1 bg-black/[0.06] hover:bg-black/10 rounded-lg"
          >
            إغلاق
          </button>
        </div>
      )}

      {/* ── مراحل خط سير الوكلاء (Workflow Pipeline) ────────────────── */}
      <div className="bg-white border border-outline rounded-2xl p-4 backdrop-blur-sm">
        <div className="text-xs font-semibold text-muted mb-3">مراحل التدفق المؤسسي (TradingAgents Pipeline):</div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          
          <div className={`p-3 rounded-xl border flex items-center gap-2.5 ${
            loading ? 'bg-purple-500/20 border-purple-500/40 animate-pulse' : (result ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700' : 'bg-surface-soft/50 border-outline text-muted')
          }`}>
            <span className="text-lg">📊</span>
            <div>
              <div className="text-xs font-bold text-ink">1. فريق المحللين</div>
              <div className="text-[10px]">فني · أساسي · أخبار · مشاعر</div>
            </div>
          </div>

          <div className={`p-3 rounded-xl border flex items-center gap-2.5 ${
            loading ? 'bg-purple-500/10 border-purple-500/30' : (result ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700' : 'bg-surface-soft/50 border-outline text-muted')
          }`}>
            <span className="text-lg">🐂</span>
            <div>
              <div className="text-xs font-bold text-ink">2. مناظرة الثور والدب</div>
              <div className="text-[10px]">حوار علمي ونقد متبادل للأدلة</div>
            </div>
          </div>

          <div className={`p-3 rounded-xl border flex items-center gap-2.5 ${
            loading ? 'bg-purple-500/10 border-purple-500/30' : (result ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700' : 'bg-surface-soft/50 border-outline text-muted')
          }`}>
            <span className="text-lg">🛡️</span>
            <div>
              <div className="text-xs font-bold text-ink">3. إدارة المخاطر</div>
              <div className="text-[10px]">تدقيق السيولة ومؤشر التذبذب</div>
            </div>
          </div>

          <div className={`p-3 rounded-xl border flex items-center gap-2.5 ${
            loading ? 'bg-purple-500/10 border-purple-500/30' : (result ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700' : 'bg-surface-soft/50 border-outline text-muted')
          }`}>
            <span className="text-lg">🎯</span>
            <div>
              <div className="text-xs font-bold text-ink">4. مدير المحفظة</div>
              <div className="text-[10px]">القرار النهائي والتسعير المقترح</div>
            </div>
          </div>

        </div>
      </div>

      {/* ── بطاقة النتيجة والقرار النهائي (Hero Verdict Card) ───────── */}
      {result && (
        <div className="bg-gradient-to-br from-white via-purple-100/40 to-surface-soft border border-purple-500/30 rounded-2xl p-6 shadow-2xl relative overflow-hidden">
          
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-6 pb-6 border-b border-outline">
            
            {/* الشارة الكبرى للقرار */}
            <div className="flex items-center gap-4">
              <div
                className={`w-20 h-20 rounded-2xl flex items-center justify-center text-4xl shadow-2xl border ${
                  action === 'BUY'
                    ? 'bg-emerald-500/20 text-emerald-700 border-emerald-500/50 '
                    : action === 'SELL'
                    ? 'bg-rose-500/20 text-rose-700 border-rose-500/50 '
                    : 'bg-amber-500/20 text-amber-700 border-amber-500/50 '
                }`}
              >
                {action === 'BUY' ? '📈' : action === 'SELL' ? '📉' : '⚖️'}
              </div>

              <div>
                <div className="flex items-center gap-2">
                  <span className="text-xs uppercase font-mono px-2 py-0.5 rounded bg-black/[0.06] text-ink">
                    {result.ticker} ({result.asset_type})
                  </span>
                  <span className="text-xs text-purple-700">تاريخ: {result.trade_date}</span>
                </div>

                <div className="text-3xl font-black mt-1 flex items-center gap-3">
                  <span
                    className={
                      action === 'BUY'
                        ? 'text-emerald-700'
                        : action === 'SELL'
                        ? 'text-rose-700'
                        : 'text-amber-700'
                    }
                  >
                    {action === 'BUY'
                      ? 'شراء (BUY)'
                      : action === 'SELL'
                      ? 'بيع (SELL)'
                      : 'تريث ومراقبة (HOLD)'}
                  </span>
                  <span className="text-sm font-normal text-muted bg-surface-soft/85 px-3 py-1 rounded-full border border-outline">
                    {noData ? 'لا بيانات سوق' : `درجة القناعة: ${result.decision.conviction}%`}
                  </span>
                </div>

                <p className="text-xs text-muted mt-1 max-w-xl">
                  {noData
                    ? 'لا توجد بيانات سوق لهذا التحليل، فلا يُعتمد عليه ولا يمكن تنفيذه.'
                    : result.decision.rationale}
                </p>
              </div>
            </div>

            {/* بطاقة المستويات السعرية وزر موافقة المستخدم */}
            <div className="flex flex-col sm:flex-row md:flex-col items-end gap-3 justify-center">
              
              {!noData && (
              <div className="flex items-center gap-4 bg-surface-soft/85 px-4 py-2.5 rounded-xl border border-outline text-xs font-mono">
                {Number(result.current_price) > 0 && (
                  <div>
                    <span className="text-muted block text-[10px]">السعر الحالي</span>
                    <span className="font-bold text-ink">{result.current_price}</span>
                  </div>
                )}
                {hasStop && (
                  <div>
                    <span className="text-rose-700 block text-[10px]">وقف الخسارة (SL)</span>
                    <span className="font-bold text-rose-700">{result.decision.suggested_sl}</span>
                  </div>
                )}
                {Number(result.decision.suggested_tp) > 0 && (
                  <div>
                    <span className="text-emerald-700 block text-[10px]">جني الأرباح (TP)</span>
                    <span className="font-bold text-emerald-700">{result.decision.suggested_tp}</span>
                  </div>
                )}
              </div>
              )}

              {/* زر طلب موافقة المستخدم للتنفيذ على MT5 */}
              {action !== 'HOLD' && !hasStop && (
                <p className="text-xs text-amber-700">لا يتضمن هذا التحليل وقف خسارة، فالتنفيذ غير متاح.</p>
              )}
              {action !== 'HOLD' && hasStop && features && !features.tradingagents_execution && (
                <p className="text-xs text-amber-700">التنفيذ اليدوي مطفأ من إعدادات الخادم.</p>
              )}
              {canExecute && paperMode && (
                <p className="text-xs text-amber-700">وضع ورقي: محاكاة بلا أوامر حقيقية.</p>
              )}

              {canExecute && (
                <button
                  onClick={() => setShowApprovalModal(true)}
                  className="w-full sm:w-auto px-5 py-2.5 rounded-xl font-bold text-sm bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white shadow-lg transition-all flex items-center justify-center gap-2 hover:scale-105 active:scale-95"
                >
                  <span>⚡</span>
                  <span>{paperMode ? 'موافقة وتسجيل صفقة ورقية' : 'موافقة وتنفيذ الصفقة على منصة MT5'}</span>
                </button>
              )}

            </div>
          </div>

          {/* ── صندوق تأكيد موافقة المستخدم (Human-in-the-Loop Confirmation Modal / Card) ── */}
          {showApprovalModal && canExecute && (
            <div className="mt-4 p-5 rounded-2xl bg-white/95 border-2 border-emerald-500/40 shadow-2xl backdrop-blur-xl animate-fade-in space-y-4">
              <div className="flex items-center justify-between border-b border-outline pb-3">
                <div className="flex items-center gap-2">
                  <span className="text-xl">⚠️</span>
                  <span className="font-bold text-base text-emerald-700">
                    {paperMode ? 'طلب موافقة على صفقة ورقية (محاكاة)' : 'طلب موافقة المستخدم للتنفيذ على MetaTrader 5'}
                  </span>
                </div>
                <button
                  onClick={() => setShowApprovalModal(false)}
                  className="text-muted hover:text-ink text-sm"
                >
                  ✕ إلغاء
                </button>
              </div>

              <p className="text-xs text-ink leading-relaxed">
                أصدر وكلاء TradingAgents إشارة <strong className="text-ink">[{result.decision.action}]</strong> لرمز{' '}
                <strong className="text-purple-700 font-mono">{result.mt5_symbol || result.ticker}</strong>. بصفتك صاحب الحساب، راجع إعدادات الأمر أدناه ثم وافق. يمر الأمر على بوابة الأمان (التراجع والسبريد والهامش) وقد تخفض حجم العقد أو ترفضه:
              </p>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="text-xs text-muted block mb-1">أقصى حجم للعقد (Lot):</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={customLot}
                    onChange={(e) => setCustomLot(e.target.value)}
                    className="w-full bg-white border border-outline-strong rounded-xl px-3 py-1.5 text-ink font-mono text-sm focus:border-emerald-400 focus:outline-none"
                  />
                </div>

                <div>
                  <label className="text-xs text-muted block mb-1">وقف الخسارة (Stop Loss):</label>
                  <input
                    type="number"
                    step="0.0001"
                    value={customSl}
                    onChange={(e) => setCustomSl(e.target.value)}
                    className="w-full bg-white border border-outline-strong rounded-xl px-3 py-1.5 text-ink font-mono text-sm focus:border-rose-400 focus:outline-none"
                    placeholder="إلزامي"
                  />
                </div>

                <div>
                  <label className="text-xs text-muted block mb-1">جني الأرباح (Take Profit):</label>
                  <input
                    type="number"
                    step="0.0001"
                    value={customTp}
                    onChange={(e) => setCustomTp(e.target.value)}
                    className="w-full bg-white border border-outline-strong rounded-xl px-3 py-1.5 text-ink font-mono text-sm focus:border-emerald-400 focus:outline-none"
                    placeholder="اختياري"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-end gap-3 pt-2">
                <button
                  onClick={() => setShowApprovalModal(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold bg-surface-soft hover:bg-outline text-ink transition-all"
                >
                  إلغاء وتجاهل
                </button>

                <button
                  onClick={handleExecuteApproval}
                  disabled={executingOnMt5 || !(parseFloat(customSl) > 0)}
                  className="px-6 py-2 rounded-xl text-sm font-bold disabled:opacity-40 disabled:cursor-not-allowed bg-emerald-600 hover:bg-emerald-500 text-white shadow-lg transition-all flex items-center gap-2"
                >
                  {executingOnMt5 ? (
                    <>
                      <span className="w-3.5 h-3.5 border-2 border-outline-strong border-t-white rounded-full animate-spin" />
                      <span>جاري التنفيذ...</span>
                    </>
                  ) : (
                    <>
                      <span>✅</span>
                      <span>{paperMode ? 'أوافق صراحةً — سجّل صفقة ورقية' : 'أوافق صراحةً — أرسل الأمر إلى MT5'}</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          )}

          {/* ── أزرار التبويبات التفصيلية ──────────────────────────── */}
          <div className="flex items-center gap-2 mt-6 border-b border-outline overflow-x-auto pb-2 scrollbar-hide text-xs font-semibold">
            <button
              onClick={() => setActiveTab('debate')}
              className={`px-4 py-2 rounded-xl transition-all flex items-center gap-2 ${
                activeTab === 'debate'
                  ? 'bg-purple-600 text-white shadow-md '
                  : 'bg-white text-muted hover:bg-black/[0.06] hover:text-ink'
              }`}
            >
              <span>🐂 vs 🐻</span>
              <span>مناظرة الثور الصاعد والدب الهابط</span>
            </button>

            <button
              onClick={() => setActiveTab('risk')}
              className={`px-4 py-2 rounded-xl transition-all flex items-center gap-2 ${
                activeTab === 'risk'
                  ? 'bg-purple-600 text-white shadow-md '
                  : 'bg-white text-muted hover:bg-black/[0.06] hover:text-ink'
              }`}
            >
              <span>🛡️</span>
              <span>لجنة إدارة المخاطر</span>
            </button>

            <button
              onClick={() => setActiveTab('analysts')}
              className={`px-4 py-2 rounded-xl transition-all flex items-center gap-2 ${
                activeTab === 'analysts'
                  ? 'bg-purple-600 text-white shadow-md '
                  : 'bg-white text-muted hover:bg-black/[0.06] hover:text-ink'
              }`}
            >
              <span>📊</span>
              <span>تقارير المحللين الأربعة</span>
            </button>

            <button
              onClick={() => setActiveTab('history')}
              className={`px-4 py-2 rounded-xl transition-all flex items-center gap-2 ${
                activeTab === 'history'
                  ? 'bg-purple-600 text-white shadow-md '
                  : 'bg-white text-muted hover:bg-black/[0.06] hover:text-ink'
              }`}
            >
              <span>📜</span>
              <span>الأرشيف وسجل التحليلات</span>
            </button>
          </div>

          {/* ── محتويات التبويبات ──────────────────────────────────── */}
          <div className="pt-4">
            
            {/* 1. مناظرة الثيران والدببة */}
            {activeTab === 'debate' && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {/* الباحث الصاعد */}
                  <div className="bg-emerald-100/20 border border-emerald-500/20 rounded-xl p-4 space-y-2">
                    <div className="flex items-center gap-2 text-emerald-700 font-bold text-sm">
                      <span>🐂</span>
                      <span>الباحث الصاعد (Bullish Researcher)</span>
                    </div>
                    {result.debate.bull_history.map((text, i) => (
                      <p key={i} className="text-xs text-ink leading-relaxed bg-surface-soft/70 p-3 rounded-lg border border-outline">
                        {text}
                      </p>
                    ))}
                  </div>

                  {/* الباحث الهابط */}
                  <div className="bg-rose-100/20 border border-rose-500/20 rounded-xl p-4 space-y-2">
                    <div className="flex items-center gap-2 text-rose-700 font-bold text-sm">
                      <span>🐻</span>
                      <span>الباحث الهابط (Bearish Researcher)</span>
                    </div>
                    {result.debate.bear_history.map((text, i) => (
                      <p key={i} className="text-xs text-ink leading-relaxed bg-surface-soft/70 p-3 rounded-lg border border-outline">
                        {text}
                      </p>
                    ))}
                  </div>
                </div>

                {result.debate.consensus && (
                  <div className="bg-white border border-purple-500/20 rounded-xl p-3 text-xs text-purple-700">
                    <strong className="text-ink block mb-1">خلاصة المناظرة وتوافق الآراء:</strong>
                    {result.debate.consensus}
                  </div>
                )}
              </div>
            )}

            {/* 2. لجنة إدارة المخاطر */}
            {activeTab === 'risk' && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="bg-white border border-blue-500/20 rounded-xl p-4 space-y-2">
                  <div className="text-blue-700 font-bold text-xs flex items-center gap-2">
                    <span>🛡️</span>
                    <span>المحاور المتشدد (Conservative)</span>
                  </div>
                  <p className="text-xs text-ink leading-relaxed bg-surface-soft/50 p-2.5 rounded-lg">
                    {result.risk_management.conservative}
                  </p>
                </div>

                <div className="bg-white border border-amber-500/20 rounded-xl p-4 space-y-2">
                  <div className="text-amber-700 font-bold text-xs flex items-center gap-2">
                    <span>⚖️</span>
                    <span>المحاور المحايد (Neutral)</span>
                  </div>
                  <p className="text-xs text-ink leading-relaxed bg-surface-soft/50 p-2.5 rounded-lg">
                    {result.risk_management.neutral}
                  </p>
                </div>

                <div className="bg-white border border-red-500/20 rounded-xl p-4 space-y-2">
                  <div className="text-rose-700 font-bold text-xs flex items-center gap-2">
                    <span>⚡</span>
                    <span>المحاور الجريء (Aggressive)</span>
                  </div>
                  <p className="text-xs text-ink leading-relaxed bg-surface-soft/50 p-2.5 rounded-lg">
                    {result.risk_management.aggressive}
                  </p>
                </div>
              </div>
            )}

            {/* 3. تقارير المحللين الأربعة */}
            {activeTab === 'analysts' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-white border border-outline rounded-xl p-4 space-y-2">
                  <div className="text-xs font-bold text-purple-700 flex items-center gap-2">
                    <span>📈</span>
                    <span>المحلل الفني (Technical Analyst)</span>
                  </div>
                  <div className="text-xs text-ink whitespace-pre-line leading-relaxed font-mono bg-surface-soft/70 p-3 rounded-lg">
                    {result.analyst_reports.market}
                  </div>
                </div>

                <div className="bg-white border border-outline rounded-xl p-4 space-y-2">
                  <div className="text-xs font-bold text-purple-700 flex items-center gap-2">
                    <span>🏢</span>
                    <span>المحلل الأساسي (Fundamentals Analyst)</span>
                  </div>
                  <div className="text-xs text-ink leading-relaxed bg-surface-soft/70 p-3 rounded-lg">
                    {result.analyst_reports.fundamentals}
                  </div>
                </div>

                <div className="bg-white border border-outline rounded-xl p-4 space-y-2">
                  <div className="text-xs font-bold text-purple-700 flex items-center gap-2">
                    <span>📰</span>
                    <span>محلل الأخبار (News Analyst)</span>
                  </div>
                  <div className="text-xs text-ink leading-relaxed bg-surface-soft/70 p-3 rounded-lg">
                    {result.analyst_reports.news}
                  </div>
                </div>

                <div className="bg-white border border-outline rounded-xl p-4 space-y-2">
                  <div className="text-xs font-bold text-purple-700 flex items-center gap-2">
                    <span>🧠</span>
                    <span>محلل المشاعر والتدفق (Sentiment Analyst)</span>
                  </div>
                  <div className="text-xs text-ink leading-relaxed bg-surface-soft/70 p-3 rounded-lg">
                    {result.analyst_reports.sentiment}
                  </div>
                </div>
              </div>
            )}

            {/* 4. سجل التحليلات السابقة */}
            {activeTab === 'history' && (
              <div className="space-y-3">
                {history.length === 0 ? (
                  <div className="text-center py-6 text-muted text-xs">لا توجد سجلات سابقة بعد.</div>
                ) : (
                  <div className="divide-y divide-outline bg-surface-soft/70 rounded-xl border border-outline overflow-hidden">
                    {history.map((h, idx) => (
                      <div
                        key={idx}
                        onClick={() => {
                          selectResult(h);
                          setSymbol(h.ticker);
                        }}
                        className="p-3.5 hover:bg-white cursor-pointer flex items-center justify-between transition-all"
                      >
                        <div className="flex items-center gap-3">
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                              lacksData(h)
                                ? 'bg-amber-500/20 text-amber-700'
                                : h.decision.action === 'BUY'
                                ? 'bg-emerald-500/20 text-emerald-700'
                                : h.decision.action === 'SELL'
                                ? 'bg-rose-500/20 text-rose-700'
                                : 'bg-amber-500/20 text-amber-700'
                            }`}
                          >
                            {lacksData(h) ? 'HOLD' : h.decision.action}
                          </span>
                          <span className="font-mono font-bold text-sm text-ink">{h.ticker}</span>
                          <span className="text-xs text-muted">({h.asset_type})</span>
                        </div>

                        <div className="flex items-center gap-3 text-xs text-muted">
                          <span>{lacksData(h) ? 'بلا بيانات' : `قناعة: ${h.decision.conviction}%`}</span>
                          <span>التاريخ: {h.trade_date}</span>
                          <span className="text-purple-700 hover:underline">عرض ◀</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

          </div>

        </div>
      )}

    </div>
  );
}

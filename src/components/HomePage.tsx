import { useState, useEffect, useRef } from 'react';
import heroPhoto from '../assets/magdi-yousif.jpg';
import { ZoneTradeBrand } from './brand/ZoneTradeLogo';

function AnimatedCounter({ target, suffix = '', prefix = '' }: { target: number; suffix?: string; prefix?: string }) {
  const [count, setCount] = useState(0);
  const ref = useRef<HTMLSpanElement>(null);
  const started = useRef(false);

  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && !started.current) {
        started.current = true;
        const duration = 2000;
        const steps = 60;
        const increment = target / steps;
        let current = 0;
        const timer = setInterval(() => {
          current += increment;
          if (current >= target) {
            setCount(target);
            clearInterval(timer);
          } else {
            setCount(Math.floor(current));
          }
        }, duration / steps);
      }
    });
    if (ref.current) observer.observe(ref.current);
    return () => observer.disconnect();
  }, [target]);

  return <span ref={ref} dir="ltr" className="inline-block">{prefix}{count.toLocaleString('en-US')}{suffix}</span>;
}

export default function HomePage({ onNavigate }: { onNavigate: (tab: string) => void }) {
  const [glowActive, setGlowActive] = useState(false);

  useEffect(() => {
    const interval = setInterval(() => setGlowActive(p => !p), 3000);
    return () => clearInterval(interval);
  }, []);

  const features = [
    { icon: '🏛️', title: 'شركة تداول TradingAgents (Tauric)', desc: 'محاكاة شركة تداول كاملة: محللون ومناظرة ثور/دب وإدارة مخاطر وموافقة يدوية لـ MT5', tab: 'tradingAgents', color: 'from-purple-600/30 to-pink-600/30', border: 'border-purple-400/50' },
    { icon: '📈', title: 'لوحة المراقبة الحية', desc: 'مراقبة حية للأداء ولحظية للسوق والصفقات', tab: 'liveDash', color: 'from-orange-500/20 to-orange-500/20', border: 'border-blue-500/30' },
    { icon: '📋', title: 'جدول حالة الأزواج', desc: 'متابعة شاملة لكافة أزواج العملات وحالتها الفنية', tab: 'pairsTable', color: 'from-emerald-500/20 to-orange-500/20', border: 'border-emerald-500/30' },
    { icon: '🎯', title: 'مركز القيادة', desc: 'إدارة تشغيل الوكلاء ومتابعة القرارات في الوقت الحقيقي', tab: 'commandCenter', color: 'from-purple-500/20 to-pink-500/20', border: 'border-purple-500/30' },
    { icon: '🤖', title: 'وكلاء الذكاء الاصطناعي', desc: 'وكلاء متخصصون يعملون 24/5 لتحليل وتنفيذ الصفقات', tab: 'aiAgents', color: 'from-orange-500/20 to-red-500/20', border: 'border-orange-500/30' },
    { icon: '💬', title: 'التواصل مع الوكلاء', desc: 'محادثة تفاعلية مباشرة مع الوكلاء للاستفسارات وتحليل السوق', tab: 'agentCommTab', color: 'from-pink-500/20 to-rose-500/20', border: 'border-pink-500/30' },
    { icon: '💎', title: 'Smart Money Concepts', desc: 'Order Blocks، Fair Value Gaps، و Liquidity Sweeps', tab: 'smc', color: 'from-yellow-500/20 to-amber-500/20', border: 'border-yellow-500/30' },
    { icon: '🧠', title: 'مصفوفة القرار', desc: 'تكامل الفيتو المؤسسي لاتخاذ قرارات عالية الدقة', tab: 'matrix', color: 'from-violet-500/20 to-indigo-500/20', border: 'border-violet-500/30' },
    { icon: '🔬', title: 'التحليل المتقدم', desc: 'تحليلات عميقة للمؤشرات الفنية والسيولة والاتجاهات', tab: 'advancedAnalytics', color: 'from-orange-500/20 to-orange-500/20', border: 'border-cyan-500/30' },
    { icon: '🤖', title: 'لوحة التعلم الآلي', desc: 'نماذج ML المتقدمة والتنبؤات الاحتمالية للاتجاه', tab: 'mlDashboard', color: 'from-indigo-500/20 to-purple-500/20', border: 'border-indigo-500/30' },
  ];

  const stats = [
    { label: 'نسبة الربح', value: 82, suffix: '%', color: 'text-emerald-700' },
    { label: 'Max Drawdown', value: 8, suffix: '%', color: 'text-yellow-700' },
    { label: 'Profit Factor', value: 28, suffix: 'x', prefix: '', display: '2.8', color: 'text-purple-700' },
    { label: 'Sharpe Ratio', value: 23, suffix: '', prefix: '', display: '2.3', color: 'text-blue-700' },
  ];

  const timeline = [
    { phase: 'المرحلة 1', title: 'الأساسيات', items: ['FSM Engine', 'Voting System', 'Decision Matrix', 'Smart Grid'], done: true },
    { phase: 'المرحلة 2', title: 'التحسينات', items: ['State E (News)', 'Member Rating', 'Portfolio Manager', 'Magic Number'], done: true },
    { phase: 'المرحلة 3', title: 'الأتمتة', items: ['Recovery Mode', 'Dashboard', 'Telegram Bot', 'AI Agents'], done: true },
    { phase: 'المرحلة 4', title: 'المستقبل', items: ['Backtester', 'Signal Generator', 'EA Configurator', 'ML Optimization'], done: false },
  ];

  return (
    <div className="space-y-16" dir="rtl">

      {/* Hero Section — full photo first, then the veil softens it and the copy rises */}
      <section className="relative overflow-hidden rounded-2xl border border-outline shadow-md bg-black h-[min(78vh,640px)] min-h-[460px]">
        <img
          src={heroPhoto}
          alt="Magdi Yousif — Zone Trade"
          className="hero-photo absolute inset-0 h-full w-full object-cover object-[38%_30%] md:object-[50%_28%] select-none"
          draggable={false}
        />

        {/* Veil: lowers contrast and gives the copy a calm, even ground (RTL: dark on the right) */}
        <div className="hero-veil absolute inset-0 bg-gradient-to-l from-black/90 via-black/70 to-black/10" />
        <div className="hero-veil absolute inset-x-0 bottom-0 h-1/3 bg-gradient-to-t from-black/60 to-transparent" />
        <div className="hero-veil absolute inset-0 bg-[radial-gradient(ellipse_at_85%_20%,rgba(254,110,0,0.22)_0%,transparent_55%)]" />

        <div className="relative z-10 h-full flex items-center px-6 sm:px-10 md:px-14">
          <div className="w-full max-w-xl text-right">
            <div className="hero-rise inline-flex items-center gap-2 px-3 h-8 bg-white/10 border border-white/20 rounded-full text-white text-xs font-semibold uppercase tracking-wider mb-6 backdrop-blur-sm" style={{ animationDelay: '2000ms' }}>
              <span className={`w-2 h-2 rounded-full bg-[#00c758] ${glowActive ? 'opacity-100' : 'opacity-60'}`} />
              نظام الجيل الثالث — V4.2 Elite Fixed
            </div>

            <div className="hero-rise mb-6 flex justify-start" style={{ animationDelay: '2150ms' }}>
              <ZoneTradeBrand tone="shell" size="xl" />
            </div>

            <p className="hero-rise text-lg md:text-xl text-white/90 mb-3 leading-relaxed" style={{ animationDelay: '2350ms' }}>
              نظام تداول فوركس من الجيل الثالث — يجمع الذكاء الاصطناعي، الشبكة الذكية، ومفاهيم Smart Money في منظومة واحدة متكاملة
            </p>
            <p className="hero-rise text-sm text-white/65 mb-8" style={{ animationDelay: '2500ms' }}>
              مبني على MetaTrader 5 | 1884 سطر برمجي احترافي | اختبرها مجاناً
            </p>

            <div className="hero-rise flex flex-wrap gap-3" style={{ animationDelay: '2700ms' }}>
              <button
                onClick={() => onNavigate('liveDash')}
                className="h-10 px-5 bg-primary hover:bg-primary-strong text-white text-sm font-semibold rounded-md shadow-sm transition-colors"
              >
                لوحة المراقبة الحية
              </button>
              <button
                onClick={() => onNavigate('commandCenter')}
                className="h-10 px-5 bg-white/10 hover:bg-white/20 border border-white/25 text-white text-sm font-semibold rounded-md backdrop-blur-sm transition-colors"
              >
                مركز القيادة
              </button>
              <button
                onClick={() => onNavigate('agentCommTab')}
                className="h-10 px-5 bg-transparent hover:bg-white/10 border border-white/25 text-white text-sm font-semibold rounded-md transition-colors"
              >
                التواصل مع الوكلاء
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Stats Section */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {[
          { label: 'Win Rate المتوقع', value: 82, suffix: '%', color: 'text-emerald-700', bg: 'from-emerald-500/10 to-green-500/10', border: 'border-emerald-500/20' },
          { label: 'Max Drawdown', value: 8, suffix: '%', color: 'text-yellow-700', bg: 'from-yellow-500/10 to-amber-500/10', border: 'border-yellow-500/20' },
          { label: 'Profit Factor', value: 280, suffix: '', color: 'text-purple-700', bg: 'from-purple-500/10 to-violet-500/10', border: 'border-purple-500/20', display: '2.8×' },
          { label: 'Sharpe Ratio', value: 230, suffix: '', color: 'text-blue-700', bg: 'from-orange-500/10 to-orange-500/10', border: 'border-blue-500/20', display: '2.3' },
        ].map((stat, i) => (
          <div key={i} className={`bg-gradient-to-br ${stat.bg} border ${stat.border} rounded-2xl p-6 text-center hover:scale-105 transition-all duration-300`}>
            <div className={`text-4xl md:text-5xl font-black ${stat.color} mb-2`}>
              {stat.display ? stat.display : <><AnimatedCounter target={stat.value} suffix={stat.suffix} /></>}
            </div>
            <div className="text-muted text-sm font-medium">{stat.label}</div>
          </div>
        ))}
      </div>

      {/* Features Grid */}
      <div>
        <div className="text-center mb-10">
          <h2 className="text-3xl md:text-4xl font-bold text-ink mb-3">🔥 مكونات النظام</h2>
          <p className="text-muted text-lg">اضغط على أي مكوّن للاطلاع على التفاصيل الكاملة</p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {features.map((f, i) => (
            <button
              key={i}
              onClick={() => onNavigate(f.tab)}
              className={`bg-gradient-to-br ${f.color} border ${f.border} rounded-2xl p-6 text-right hover:scale-[1.02] hover:shadow-2xl transition-all duration-300 group`}
            >
              <div className="flex items-start gap-4">
                <div className="text-4xl group-hover:scale-110 transition-transform duration-300">{f.icon}</div>
                <div>
                  <h3 className="text-ink font-bold text-lg mb-1">{f.title}</h3>
                  <p className="text-muted text-sm leading-relaxed">{f.desc}</p>
                </div>
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Development Timeline */}
      <div>
        <div className="text-center mb-10">
          <h2 className="text-3xl md:text-4xl font-bold text-ink mb-3">🗺️ خارطة التطوير</h2>
          <p className="text-muted text-lg">رحلة التطوير من الأساسيات إلى الذكاء الاصطناعي الكامل</p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {timeline.map((phase, i) => (
            <div key={i} className={`relative rounded-2xl p-6 border ${phase.done ? 'bg-gradient-to-br from-emerald-500/10 to-green-500/5 border-emerald-500/30' : 'bg-gradient-to-br from-purple-500/10 to-violet-500/5 border-purple-500/30'}`}>
              {/* Connection line */}
              {i < timeline.length - 1 && (
                <div className="hidden md:block absolute top-1/2 -left-2 w-4 h-0.5 bg-gray-600 z-10" />
              )}
              <div className={`text-xs font-bold mb-2 ${phase.done ? 'text-emerald-700' : 'text-purple-700'}`}>
                {phase.done ? '✅' : '🔄'} {phase.phase}
              </div>
              <h3 className="text-ink font-bold text-base mb-3">{phase.title}</h3>
              <ul className="space-y-1">
                {phase.items.map((item, j) => (
                  <li key={j} className={`text-sm flex items-center gap-2 ${phase.done ? 'text-emerald-700' : 'text-purple-700'}`}>
                    <span>{phase.done ? '✓' : '○'}</span>
                    {item}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>

      {/* Quick Start */}
      <div className="bg-gradient-to-br from-white to-surface-soft border border-outline rounded-3xl p-8">
        <h2 className="text-3xl font-bold text-ink mb-8 text-center">⚡ البدء السريع</h2>
        <div className="grid md:grid-cols-3 gap-6">
          {[
            { step: '1', icon: '📥', title: 'تحميل الكود', desc: 'اذهب إلى تبويب "الكود المجاني" وحمّل ملف MQL5', action: 'freeCode', btn: 'تحميل الآن' },
            { step: '2', icon: '⚙️', title: 'ضبط الإعدادات', desc: 'استخدم EA Configurator لضبط إعداداتك بسهولة', action: 'eaConfig', btn: 'ضبط الإعدادات' },
            { step: '3', icon: '🚀', title: 'اختبر وانطلق', desc: 'شغّل على حساب Demo شهراً قبل Live', action: 'backtester', btn: 'ابدأ الاختبار' },
          ].map((s, i) => (
            <div key={i} className="text-center">
              <div className="w-14 h-14 bg-gradient-to-br from-purple-500 to-pink-500 rounded-2xl flex items-center justify-center text-2xl mx-auto mb-4 shadow-lg ">
                {s.icon}
              </div>
              <div className="text-purple-700 text-xs font-bold mb-1">الخطوة {s.step}</div>
              <h3 className="text-ink font-bold text-lg mb-2">{s.title}</h3>
              <p className="text-muted text-sm mb-4">{s.desc}</p>
              <button
                onClick={() => onNavigate(s.action)}
                className="px-5 py-2 bg-purple-500/20 hover:bg-purple-500/40 border border-purple-400/30 text-purple-700 text-sm font-semibold rounded-xl transition-all duration-200"
              >
                {s.btn}
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Warning Banner */}
      <div className="bg-gradient-to-r from-yellow-500/10 to-orange-500/10 border border-yellow-500/30 rounded-2xl p-6 flex gap-4 items-start">
        <span className="text-3xl flex-shrink-0">⚠️</span>
        <div>
          <h3 className="text-yellow-700 font-bold text-lg mb-1">تحذير مهم</h3>
          <p className="text-ink text-sm leading-relaxed">
            التداول في الفوركس ينطوي على مخاطر عالية وقد تخسر كل رأس مالك. هذا النظام للأغراض التعليمية. اختبر دائماً على حساب تجريبي أولاً لمدة لا تقل عن شهر قبل الانتقال للحساب الحقيقي. لا تستثمر أموالاً لا تستطيع تحمل خسارتها.
          </p>
        </div>
      </div>

    </div>
  );
}

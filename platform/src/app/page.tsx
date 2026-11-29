import Link from 'next/link'
import Image from 'next/image'
import type { Metadata } from 'next'
import { Search, Zap, Eye, Brain, Trophy, Gem, Gift, Crown, Check, ArrowLeft, TriangleAlert } from 'lucide-react'
import { ZoneTradeBrand } from '@/components/brand/ZoneTradeLogo'

export const metadata: Metadata = {
  title: 'Zone Trade — Magdi Yousif | نظام التداول الذكي بالذكاء الاصطناعي',
  description: '4 وكلاء ذكاء اصطناعي يعملون على 15 زوجاً في MT5. جرّب مجاناً لمدة 30 يوماً.',
}

const agents = [
  { icon: Search, name: 'محلل السوق', desc: 'يحلل الأزواج كل 5 ثواني باستخدام 10+ مؤشر فني وآلية FSM للتعرف على حالة السوق' },
  { icon: Zap, name: 'منفذ الصفقات', desc: 'يُنفّذ الصفقات بدقة مع إدارة المخاطر التلقائية، SL/TP ديناميكي، وإغلاق جزئي متعدد المستويات' },
  { icon: Eye, name: 'وكيل المراقبة', desc: 'يراقب الصفقات المفتوحة كل ثانية، ينقل SL لنقطة التعادل، ويُفعّل Trailing Stop تلقائياً' },
  { icon: Brain, name: 'وكيل التعلم', desc: 'يحلل أداء الصفقات السابقة كل ساعة ويُعدّل أوزان المؤشرات لتحسين الدقة مع الوقت' },
]

const steps = [
  { num: '01', title: 'سجّل حساباً مجاناً', desc: 'أنشئ حسابك بالبريد الإلكتروني أو Google. التجربة المجانية 30 يوم تبدأ فوراً.' },
  { num: '02', title: 'ربط حسابك في MT5', desc: 'أضف بيانات حسابك (رقم الحساب + كلمة المرور + اسم السيرفر). تُحفظ مشفّرة بأمان.' },
  { num: '03', title: 'حمّل وشغّل الـ Agent', desc: 'نزّل برنامج صغير على جهازك (Windows) يتصل بـ MT5 محلياً ويرسل البيانات للسحابة.' },
  { num: '04', title: 'تابع من أي مكان', desc: 'افتح Dashboard الموقع من أي جهاز أو موبايل وتابع الوكلاء والصفقات في الوقت الفعلي.' },
]

const majors = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'USDCHF', 'NZDUSD']
const crosses = ['EURJPY', 'GBPJPY', 'EURGBP', 'EURAUD', 'EURCAD', 'GBPAUD', 'AUDCAD', 'NZDJPY']

function Tick({ children }: { children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-2.5 py-2 border-b border-outline last:border-0 text-muted text-sm">
      <Check className="h-4 w-4 text-primary flex-shrink-0" strokeWidth={2.5} />
      {children}
    </li>
  )
}

export default function LandingPage() {
  return (
    <main className="bg-paper text-ink">
      {/* ── Header: frosted shell ───────────────────────────── */}
      <header className="shell-glass fixed top-0 inset-x-0 z-50 h-16 border-b px-5 md:px-10 flex items-center justify-between">
        <ZoneTradeBrand tone="shell" size="sm" />
        <nav className="flex items-center gap-2">
          <Link href="/sign-in" className="text-white/80 hover:text-white text-sm font-semibold px-4 h-10 inline-flex items-center rounded-lg hover:bg-white/10 transition-colors">
            تسجيل الدخول
          </Link>
          <Link href="/sign-up" className="btn-primary">
            ابدأ مجاناً
            <ArrowLeft className="h-4 w-4" />
          </Link>
        </nav>
      </header>

      {/* ── Hero: the full photo first, then a veil softens it and the copy rises ── */}
      <section className="relative isolate overflow-hidden bg-black min-h-[100svh]">
        <Image
          src="/magdi-yousif.jpg"
          alt="Magdi Yousif — Zone Trade"
          fill
          priority
          sizes="100vw"
          className="hero-photo object-cover object-[36%_30%] md:object-[50%_26%] select-none"
        />
        <div className="hero-veil absolute inset-0 bg-gradient-to-l from-black/90 via-black/70 to-black/15" />
        <div className="hero-veil absolute inset-x-0 bottom-0 h-1/3 bg-gradient-to-t from-black/70 to-transparent" />
        <div className="hero-veil absolute inset-0 bg-[radial-gradient(ellipse_at_85%_20%,rgba(254,110,0,0.22)_0%,transparent_55%)]" />

        <div className="relative z-10 min-h-[100svh] flex items-center px-6 sm:px-10 md:px-16 pt-24 pb-16">
          <div className="w-full max-w-2xl text-right">
            <div className="hero-rise inline-flex items-center gap-2 px-3 h-8 bg-white/10 border border-white/20 rounded-full text-white text-xs font-semibold backdrop-blur-sm mb-6" style={{ animationDelay: '2000ms' }}>
              <span className="w-2 h-2 rounded-full bg-[#00c758]" />
              نظام الذكاء الاصطناعي — 4 وكلاء | 15 زوجاً
            </div>

            <div className="hero-rise mb-8 flex justify-start" style={{ animationDelay: '2150ms' }}>
              <ZoneTradeBrand tone="shell" size="xl" />
            </div>

            <h1 className="hero-rise text-4xl md:text-6xl font-extrabold leading-tight text-white mb-5" style={{ animationDelay: '2350ms' }}>
              تداول أذكى مع <span className="text-[#ff8a33]">الذكاء الاصطناعي</span>
            </h1>
            <p className="hero-rise text-lg md:text-xl text-white/85 leading-relaxed max-w-xl mb-9" style={{ animationDelay: '2500ms' }}>
              4 وكلاء ذكاء اصطناعي يعملون على 15 زوجاً في حسابك: محلل السوق، منفذ الصفقات، المراقب، والمتعلم المستمر.
            </p>

            <div className="hero-rise flex flex-wrap gap-3 mb-12" style={{ animationDelay: '2700ms' }}>
              <Link href="/sign-up" className="btn-primary !h-12 !px-7 !text-base">
                ابدأ التجربة المجانية (30 يوم)
              </Link>
              <Link href="#how-it-works" className="h-12 px-7 inline-flex items-center rounded-md border border-white/30 bg-white/10 text-white text-base font-medium backdrop-blur-sm hover:bg-white/20 transition-colors">
                كيف يعمل؟
              </Link>
            </div>

            <div className="hero-rise flex flex-wrap gap-10" style={{ animationDelay: '2900ms' }}>
              {[
                { num: '15', label: 'زوج عملات مدعوم' },
                { num: '30', label: 'يوم تجربة مجانية' },
                { num: '24/7', label: 'تداول مستمر' },
              ].map(stat => (
                <div key={stat.label}>
                  <div className="text-4xl font-extrabold text-[#ff8a33] tabular-nums">{stat.num}</div>
                  <div className="text-white/65 text-sm mt-1">{stat.label}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* ── الوكلاء الأربعة ─────────────────────────────────── */}
      <section className="py-24 px-6 md:px-10">
        <div className="max-w-[1100px] mx-auto">
          <h2 className="text-center text-3xl md:text-4xl font-bold mb-3">الوكلاء الأربعة</h2>
          <p className="text-center text-muted mb-14 text-lg">كل وكيل مختص في مهمة محددة، يعملون معاً كفريق متكامل</p>

          <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(240px,1fr))]">
            {agents.map(agent => (
              <div key={agent.name} className="glass-card p-7 text-center">
                <div className="mx-auto mb-4 h-12 w-12 rounded-lg bg-primary/10 text-primary grid place-items-center border border-primary/20">
                  <agent.icon className="h-6 w-6" strokeWidth={1.9} />
                </div>
                <div className="text-lg font-bold mb-3">{agent.name}</div>
                <div className="text-muted text-sm leading-7">{agent.desc}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── الأزواج المدعومة ────────────────────────────────── */}
      <section className="py-20 px-6 md:px-10 bg-surface-soft/60 border-y border-outline">
        <div className="max-w-[1000px] mx-auto">
          <h2 className="text-center text-3xl font-bold mb-3">15 زوج عملات مدعوم</h2>
          <p className="text-center text-muted mb-12">الوكلاء يعملون على الأزواج الرئيسية والثانوية في آنٍ واحد — أدنى لوت 0.01</p>

          <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(280px,1fr))]">
            {[
              { title: 'الأزواج الرئيسية (Majors)', icon: Trophy, pairs: majors },
              { title: 'الأزواج الثانوية (Crosses)', icon: Gem, pairs: crosses },
            ].map(group => (
              <div key={group.title} className="glass-card p-6">
                <div className="flex items-center gap-2 text-primary-strong font-bold mb-4">
                  <group.icon className="h-5 w-5" strokeWidth={1.9} />
                  {group.title}
                </div>
                <div className="flex flex-wrap gap-2" dir="ltr">
                  {group.pairs.map(p => (
                    <span key={p} className="bg-surface-soft border border-outline rounded-md px-3 py-1 font-mono text-sm font-semibold text-ink">{p}</span>
                  ))}
                </div>
              </div>
            ))}
          </div>

          <p className="mt-8 text-center text-muted text-sm bg-white border border-outline rounded-lg px-5 py-3">
            الحد الأدنى للوت: <strong className="text-ink">0.01</strong> لكل زوج &nbsp;|&nbsp;
            يُفعَّل التداول عند تحقق شروط مجلس التصويت (9 مؤشرات) + FSM
          </p>
        </div>
      </section>

      {/* ── كيف يعمل ────────────────────────────────────────── */}
      <section id="how-it-works" className="py-24 px-6 md:px-10">
        <div className="max-w-[800px] mx-auto">
          <h2 className="text-center text-3xl md:text-4xl font-bold mb-3">ابدأ في 4 خطوات فقط</h2>
          <p className="text-center text-muted mb-14 text-lg">من التسجيل إلى التداول الفعلي في دقائق</p>

          <div className="flex flex-col gap-4">
            {steps.map(step => (
              <div key={step.num} className="glass-card p-6 flex gap-5 items-start">
                <div className="h-12 w-12 rounded-lg flex-shrink-0 grid place-items-center bg-primary text-white font-bold tabular-nums">{step.num}</div>
                <div>
                  <div className="text-lg font-bold mb-1.5">{step.title}</div>
                  <div className="text-muted leading-7">{step.desc}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── الأسعار ─────────────────────────────────────────── */}
      <section id="pricing" className="py-24 px-6 md:px-10 bg-surface-soft/60 border-y border-outline">
        <div className="max-w-[900px] mx-auto">
          <h2 className="text-center text-3xl md:text-4xl font-bold mb-3">خطط الأسعار</h2>
          <p className="text-center text-muted mb-14 text-lg">ابدأ مجاناً، ادفع فقط إذا أعجبك</p>

          <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(260px,1fr))] items-stretch">
            {/* تجربة مجانية */}
            <div className="glass-card p-8 text-center flex flex-col">
              <div className="mx-auto mb-3 h-11 w-11 rounded-lg bg-surface-soft text-ink grid place-items-center"><Gift className="h-5 w-5" /></div>
              <div className="text-lg font-bold mb-2">تجربة مجانية</div>
              <div className="text-5xl font-extrabold text-ink mb-1 tabular-nums">$0</div>
              <div className="text-muted mb-6">لمدة 30 يوماً</div>
              <ul className="text-right mb-8 flex-1">
                {['جميع المميزات', '4 وكلاء ذكاء اصطناعي', '15 زوج مدعوم', 'Dashboard كامل'].map(f => <Tick key={f}>{f}</Tick>)}
              </ul>
              <Link href="/sign-up" className="btn-secondary w-full">ابدأ مجاناً</Link>
            </div>

            {/* شهري */}
            <div className="glass-card p-8 text-center flex flex-col relative !border-2 !border-primary shadow-md">
              <div className="absolute -top-3 left-1/2 -translate-x-1/2 bg-primary text-white px-4 py-1 rounded-full text-xs font-bold">الأكثر شيوعاً</div>
              <div className="mx-auto mb-3 h-11 w-11 rounded-lg bg-primary/10 text-primary grid place-items-center"><Zap className="h-5 w-5" /></div>
              <div className="text-lg font-bold mb-2">الخطة الشهرية</div>
              <div className="text-5xl font-extrabold text-primary mb-1 tabular-nums">$29</div>
              <div className="text-muted mb-6">/ شهرياً</div>
              <ul className="text-right mb-8 flex-1">
                {['جميع المميزات', '4 وكلاء ذكاء اصطناعي', '15 زوج مدعوم', 'Dashboard كامل', 'دعم فني'].map(f => <Tick key={f}>{f}</Tick>)}
              </ul>
              <Link href="/sign-up" className="btn-primary w-full">اشترك الآن</Link>
            </div>

            {/* سنوي */}
            <div className="glass-card p-8 text-center flex flex-col">
              <div className="mx-auto mb-3 h-11 w-11 rounded-lg bg-surface-soft text-ink grid place-items-center"><Crown className="h-5 w-5" /></div>
              <div className="text-lg font-bold mb-2">الخطة السنوية</div>
              <div className="text-5xl font-extrabold text-ink mb-1 tabular-nums">$199</div>
              <div className="text-muted mb-1">/ سنوياً</div>
              <div className="text-[#016630] text-sm font-semibold mb-5">وفّر 43% ($149)</div>
              <ul className="text-right mb-8 flex-1">
                {['جميع المميزات', '4 وكلاء ذكاء اصطناعي', '15 زوج مدعوم', 'Dashboard كامل', 'دعم فني أولوية'].map(f => <Tick key={f}>{f}</Tick>)}
              </ul>
              <Link href="/sign-up" className="btn-secondary w-full">اشترك سنوياً</Link>
            </div>
          </div>

          <div className="text-center mt-12">
            <p className="text-muted mb-4">طرق الدفع المتاحة</p>
            <div className="flex gap-3 justify-center flex-wrap">
              {['Stripe', 'PayPal', 'Vodafone Cash', 'InstaPay'].map(m => (
                <span key={m} className="bg-white border border-outline rounded-lg px-4 py-2 text-ink text-sm font-semibold" dir="ltr">{m}</span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* ── CTA ─────────────────────────────────────────────── */}
      <section className="py-24 px-6 text-center">
        <h2 className="text-3xl md:text-4xl font-bold mb-4">جاهز للبدء؟</h2>
        <p className="text-muted text-lg mb-10">30 يوماً مجاناً. لا حاجة لبطاقة ائتمان.</p>
        <Link href="/sign-up" className="btn-primary !h-12 !px-9 !text-base">ابدأ التجربة المجانية الآن</Link>
      </section>

      {/* ── Footer: frosted shell ───────────────────────────── */}
      <footer className="shell-glass border-t px-6 py-10 text-center">
        <div className="flex justify-center mb-4"><ZoneTradeBrand tone="shell" size="md" /></div>
        <p className="text-white/70 text-sm">
          © 2026 Zone Trade — Magdi Yousif. جميع الحقوق محفوظة.
        </p>
        <p className="text-white/60 text-xs mt-2 inline-flex items-center gap-1.5">
          <TriangleAlert className="h-3.5 w-3.5" /> تحذير: التداول ينطوي على مخاطر. لا نضمن أرباحاً.
        </p>
      </footer>
    </main>
  )
}

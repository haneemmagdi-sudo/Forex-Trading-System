import { useState } from 'react';
import {
  House, Building2, Activity, Table2, Microscope, Globe, Brain, Target, Bot,
  MessagesSquare, Gem, Plug, LayoutDashboard, BrainCircuit, LineChart, Gamepad2,
  FlaskConical, ChevronsLeft, ChevronsRight, Search,
  type LucideIcon,
} from 'lucide-react';
import { ZoneTradeBrand, ZoneTradeMark } from './components/brand/ZoneTradeLogo';
import LocalClock from './components/brand/LocalClock';
import ApiTokenControl from './components/ApiTokenControl';
import { useApiData, type Features } from './utils/useBackend';
import DecisionMatrix from './components/advanced/DecisionMatrix';
import LiveDashboard from './components/advanced/LiveDashboard';
import AdvancedAnalytics from './components/advanced/AdvancedAnalytics';
import PairsStatusTable from './components/advanced/PairsStatusTable';
import OpenBBDashboard from './components/advanced/OpenBBDashboard';
import AgentsOverview from './components/ai-agents/AgentsOverview';
import SmartMoneyConcepts from './components/ai-agents/SmartMoneyConcepts';
import MT5Integration from './components/ai-agents/MT5Integration';
import AgentsDashboard from './components/ai-agents/AgentsDashboard';
import CommandCenter from './components/ai-agents/CommandCenter';
import AgentCommunication from './components/ai-agents/AgentCommunication';
import HomePage from './components/HomePage';
import MLDashboard from './components/ml/MLDashboard';
import LSTMPredictor from './components/ml/LSTMPredictor';
import ReinforcementLearning from './components/ml/ReinforcementLearning';
import SentimentAnalysis from './components/ml/SentimentAnalysis';
import TradingAgentsPage from './components/tradingagents/TradingAgentsPage';

// =====================================================================
// تعريف مجموعات التبويبات (النظام المؤسسي السريع)
// =====================================================================
const TAB_GROUPS: { group: string; tabs: { id: string; label: string; icon: LucideIcon; isNew?: boolean }[] }[] = [
  {
    group: 'الرئيسية',
    tabs: [
      { id: 'home', label: 'الصفحة الرئيسية', icon: House },
    ],
  },
  {
    group: 'شركة TradingAgents',
    tabs: [
      { id: 'tradingAgents', label: 'TradingAgents — شركة تداول LangGraph', icon: Building2, isNew: true },
    ],
  },
  {
    group: 'التحليل والإشارات',
    tabs: [
      { id: 'liveDash', label: 'لوحة المراقبة الحية', icon: Activity, isNew: true },
      { id: 'pairsTable', label: 'جدول حالة الأزواج', icon: Table2, isNew: true },
      { id: 'advancedAnalytics', label: 'التحليل المتقدم', icon: Microscope, isNew: true },
      { id: 'openbb', label: 'بوابة بيانات OpenBB', icon: Globe, isNew: true },
    ],
  },
  {
    group: 'نظام FSM',
    tabs: [
      { id: 'matrix', label: 'مصفوفة القرار', icon: Brain },
    ],
  },
  {
    group: 'وكلاء الذكاء الاصطناعي',
    tabs: [
      { id: 'commandCenter', label: 'مركز القيادة', icon: Target, isNew: true },
      { id: 'aiAgents', label: 'وكلاء AI', icon: Bot },
      { id: 'agentCommTab', label: 'التواصل مع الوكلاء', icon: MessagesSquare, isNew: true },
      { id: 'smc', label: 'Smart Money Concepts', icon: Gem },
      { id: 'mt5', label: 'MT5 Integration', icon: Plug },
      { id: 'aiDashboard', label: 'AI Dashboard', icon: LayoutDashboard },
    ],
  },
  {
    group: 'التعلم الآلي (المرحلة 5)',
    tabs: [
      { id: 'mlDashboard', label: 'لوحة ML', icon: BrainCircuit, isNew: true },
      { id: 'lstm', label: 'LSTM — التنبؤ بالأسعار', icon: LineChart, isNew: true },
      { id: 'rl', label: 'Reinforcement Learning', icon: Gamepad2, isNew: true },
      { id: 'sentiment', label: 'تحليل المشاعر', icon: FlaskConical, isNew: true },
    ],
  },
];

export default function AppAdvanced() {
  const [activeTab, setActiveTab] = useState('home');
  // Narrow screens start with the 64px rail; the full sidebar then overlays the content
  const [sidebarOpen, setSidebarOpen] = useState(() => typeof window === 'undefined' || window.innerWidth >= 1024);
  const [searchQuery, setSearchQuery] = useState('');

  // صفحتان تبقيان مخفيتين حتى يُشغَّل مفتاحهما في الخادم
  const { data: features } = useApiData<Features>('/api/features', 30_000);
  const hiddenTabs: Record<string, boolean> = { lstm: !features?.lstm_page, rl: !features?.rl_page };
  const tabGroups = TAB_GROUPS.map(g => ({ ...g, tabs: g.tabs.filter(t => !hiddenTabs[t.id]) }));

  const allTabs = tabGroups.flatMap(g => g.tabs);

  const filteredGroups = searchQuery
    ? [{
        group: 'نتائج البحث',
        tabs: allTabs.filter(t =>
          t.label.includes(searchQuery) || t.id.toLowerCase().includes(searchQuery.toLowerCase())
        ),
      }]
    : tabGroups;

  const activeTabInfo = allTabs.find(t => t.id === activeTab);

  const renderContent = () => {
    switch (activeTab) {
      case 'home': return <HomePage onNavigate={setActiveTab} />;
      case 'tradingAgents': return <TradingAgentsPage />;
      case 'liveDash': return <LiveDashboard />;
      case 'pairsTable': return <PairsStatusTable />;
      case 'advancedAnalytics': return <AdvancedAnalytics />;
      case 'openbb': return <OpenBBDashboard />;
      case 'matrix': return <DecisionMatrix />;
      case 'commandCenter': return <CommandCenter />;
      case 'aiAgents': return <AgentsOverview />;
      case 'agentCommTab': return <AgentCommunication />;
      case 'smc': return <SmartMoneyConcepts />;
      case 'mt5': return <MT5Integration />;
      case 'aiDashboard': return <AgentsDashboard />;
      case 'mlDashboard': return <MLDashboard />;
      case 'lstm': return <LSTMPredictor />;
      case 'rl': return <ReinforcementLearning />;
      case 'sentiment': return <SentimentAnalysis />;
      default: return <HomePage onNavigate={setActiveTab} />;
    }
  };

  const ActiveIcon = activeTabInfo?.icon ?? House;

  return (
    <div className="min-h-screen bg-paper text-ink flex" dir="rtl">

      {/* ====================================================
          SIDEBAR — dark frosted glass shell
      ==================================================== */}
      {sidebarOpen && <div className="w-16 flex-shrink-0 lg:hidden" aria-hidden="true" />}
      <aside className={`shell-glass flex-shrink-0 border-l flex flex-col transition-all duration-300 ${sidebarOpen ? 'w-64 max-lg:fixed max-lg:right-0 max-lg:shadow-xl' : 'w-16'} sticky top-0 h-screen overflow-hidden z-40`}>

        {/* Brand */}
        <div className="h-16 flex items-center justify-between px-4 border-b border-white/10 flex-shrink-0">
          {sidebarOpen ? (
            <ZoneTradeBrand tone="shell" size="sm" />
          ) : (
            <ZoneTradeMark size={32} className="flex-shrink-0" />
          )}
          {sidebarOpen && (
            <button
              onClick={() => setSidebarOpen(false)}
              aria-label="طي الشريط الجانبي"
              className="h-8 w-8 grid place-items-center rounded-lg text-white/70 hover:text-white hover:bg-primary transition-colors flex-shrink-0"
            >
              <ChevronsRight className="h-4 w-4" />
            </button>
          )}
        </div>
        {!sidebarOpen && (
          <button
            onClick={() => setSidebarOpen(true)}
            aria-label="توسيع الشريط الجانبي"
            className="mx-auto mt-3 h-9 w-9 grid place-items-center rounded-lg text-white/70 hover:text-white hover:bg-primary transition-colors flex-shrink-0"
          >
            <ChevronsLeft className="h-4 w-4" />
          </button>
        )}

        {/* Search */}
        {sidebarOpen && (
          <div className="p-3 flex-shrink-0">
            <div className="relative">
              <Search className="absolute top-1/2 -translate-y-1/2 end-3 h-4 w-4 text-white/55 pointer-events-none" />
              <input
                type="text"
                placeholder="بحث..."
                value={searchQuery}
                onChange={e => setSearchQuery(e.target.value)}
                className="shell-input w-full pe-9"
              />
            </div>
          </div>
        )}

        {/* Navigation */}
        <nav className="flex-1 overflow-y-auto py-2 px-2 scrollbar-hide">
          {filteredGroups.map((group, gi) => (
            <div key={gi} className="mb-3">
              {sidebarOpen && (
                <div className="px-3 pb-1.5 text-[11px] font-semibold text-white/50 uppercase tracking-wider">
                  {group.group}
                </div>
              )}

              <div className="space-y-0.5">
                {group.tabs.map(tab => {
                  const Icon = tab.icon;
                  const active = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      onClick={() => { setActiveTab(tab.id); setSearchQuery(''); }}
                      title={!sidebarOpen ? tab.label : undefined}
                      aria-current={active ? 'page' : undefined}
                      className={`w-full flex items-center gap-3 rounded-lg px-3 py-1.5 transition-colors duration-150 ${
                        active
                          ? 'bg-primary text-white'
                          : 'text-white/70 hover:text-white hover:bg-primary'
                      } ${sidebarOpen ? '' : 'justify-center px-0 h-9'}`}
                    >
                      <Icon className="h-4 w-4 flex-shrink-0" strokeWidth={1.9} />
                      {sidebarOpen && (
                        <span className="text-[13px] font-bold truncate flex-1 text-right">{tab.label}</span>
                      )}
                      {sidebarOpen && tab.isNew && (
                        <span className="text-[11px] font-semibold bg-white/20 text-white px-1.5 py-0.5 rounded-full flex-shrink-0">جديد</span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* Footer */}
        {sidebarOpen && (
          <div className="p-3 border-t border-white/10 flex-shrink-0 space-y-2">
            <button
              onClick={() => setActiveTab('liveDash')}
              className="w-full h-10 rounded-md bg-primary text-white text-sm font-semibold uppercase tracking-wide hover:bg-primary-strong transition-colors"
            >
              لوحة المراقبة الحية
            </button>
            <div className="text-center text-white/50 text-[11px] tracking-[0.2em] uppercase font-brand" dir="ltr">
              Zone Trade · Magdi Yousif
            </div>
          </div>
        )}
      </aside>

      {/* ====================================================
          MAIN
      ==================================================== */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">

        {/* Top bar — frosted shell with the local clock */}
        <header className="shell-glass border-b flex-shrink-0 sticky top-0 z-30 h-16">
          <div className="h-full px-6 grid grid-cols-[1fr_auto_1fr] items-center gap-4">
            {/* Breadcrumb (start) */}
            <div className="flex items-center gap-2 min-w-0">
              <ActiveIcon className="h-4 w-4 text-[#ff8a33] flex-shrink-0" strokeWidth={2} />
              <span className="text-white/60 text-xs font-semibold uppercase tracking-wider hidden md:block font-brand" dir="ltr">Zone Trade</span>
              <span className="text-white/30 hidden md:block">/</span>
              <span className="text-white text-sm font-bold truncate">
                {activeTabInfo?.label || 'الصفحة الرئيسية'}
              </span>
            </div>

            {/* Local clock (center) */}
            <LocalClock />

            {/* Status (end) */}
            <div className="flex items-center gap-2 justify-self-end">
              <ApiTokenControl />
              <div className="hidden md:flex items-center gap-1.5 px-3 h-8 bg-white/10 border border-white/10 rounded-md">
                <span className="w-1.5 h-1.5 bg-[#00c758] rounded-full animate-pulse" />
                <span className="text-white text-xs font-semibold uppercase tracking-wider">V4.2 Elite</span>
              </div>
            </div>
          </div>
        </header>

        {/* Page Content */}
        <main className="flex-1 overflow-y-auto p-6">
          <div className="max-w-[1400px] mx-auto animate-fadeIn">
            {renderContent()}
          </div>
        </main>

        {/* Footer */}
        <footer className="border-t border-outline py-3 px-6 flex-shrink-0">
          <p className="text-center text-muted text-xs">
            Zone Trade — <span dir="ltr" className="font-brand font-semibold tracking-wider">Magdi Yousif</span> · نظام تداول متقدم | FSM + AI Voting + Smart Grid + AI Agents
          </p>
        </footer>
      </div>
    </div>
  );
}

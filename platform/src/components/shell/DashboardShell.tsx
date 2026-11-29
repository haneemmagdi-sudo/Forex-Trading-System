import Link from 'next/link'
import type { ReactNode } from 'react'
import { ZoneTradeBrand } from '@/components/brand/ZoneTradeLogo'
import LocalClock from '@/components/brand/LocalClock'
import { SidebarNav, HeaderTitle } from './DashboardNav'

interface DashboardShellProps {
  children: ReactNode
  /** Clerk's <UserButton /> (kept in the layout so this shell stays presentational) */
  userSlot?: ReactNode
  userName?: string | null
  email?: string | null
  loginNumber: number | null
  isAgentOnline: boolean
}

export default function DashboardShell({
  children,
  userSlot,
  userName,
  email,
  loginNumber,
  isAgentOnline,
}: DashboardShellProps) {
  return (
    <div className="min-h-screen bg-paper text-ink flex flex-col md:flex-row" dir="rtl">
      {/* ── Sidebar: dark frosted glass ───────────────────────── */}
      <aside className="shell-glass w-full md:w-64 flex-shrink-0 border-l flex flex-col md:sticky md:top-0 md:h-screen z-40">
        <div className="h-16 px-5 border-b border-white/10 flex items-center">
          <ZoneTradeBrand tone="shell" size="sm" />
        </div>

        <div className="p-4 border-b border-white/10 flex items-center gap-3">
          {userSlot}
          <div className="flex flex-col text-right min-w-0">
            <span className="text-xs font-bold text-white truncate max-w-[150px]">{userName || 'مستخدم المنصة'}</span>
            <span className="text-[11px] text-white/60 truncate max-w-[150px]">{email}</span>
          </div>
        </div>

        <SidebarNav />

        <div className="p-3 border-t border-white/10">
          <div className="rounded-lg border border-white/10 bg-white/10 p-3 flex items-center justify-between">
            <div className="flex flex-col text-right">
              <span className="text-[11px] text-white/60">حالة الـ MT5 Agent</span>
              <span className="text-xs font-bold text-white">
                {loginNumber ? `حساب: ${loginNumber}` : 'غير مربوط'}
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              <span className={`h-2 w-2 rounded-full ${isAgentOnline ? 'bg-[#00c758]' : 'bg-[#fb2c36]'}`} />
              <span className="text-[11px] font-bold text-white/80">{isAgentOnline ? 'متصل' : 'أوفلاين'}</span>
            </div>
          </div>
          <div className="mt-3 text-center text-white/50 text-[11px] tracking-[0.2em] uppercase font-brand" dir="ltr">
            Zone Trade · Magdi Yousif
          </div>
        </div>
      </aside>

      {/* ── Main ──────────────────────────────────────────────── */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="shell-glass h-16 px-4 md:px-8 border-b sticky top-0 z-30 grid grid-cols-[1fr_auto_1fr] items-center gap-4">
          <HeaderTitle />
          <LocalClock />
          <div className="justify-self-end">
            <Link
              href="/"
              className="text-xs font-semibold text-white bg-white/10 border border-white/10 px-3.5 h-8 inline-flex items-center rounded-md hover:bg-primary transition-colors"
            >
              الرئيسية
            </Link>
          </div>
        </header>

        <main className="flex-1 p-6 md:p-8 space-y-8 overflow-y-auto">{children}</main>
      </div>
    </div>
  )
}

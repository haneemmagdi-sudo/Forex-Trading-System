'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { LayoutDashboard, Radio, CreditCard, Settings } from 'lucide-react'

const navItems = [
  { name: 'لوحة التحكم', href: '/dashboard', icon: LayoutDashboard },
  { name: 'ربط حساب MT5', href: '/connect-mt5', icon: Radio },
  { name: 'الاشتراك والأسعار', href: '/subscription', icon: CreditCard },
  { name: 'الإعدادات', href: '/settings', icon: Settings },
]

export function SidebarNav() {
  const pathname = usePathname()
  return (
    <nav className="flex-1 p-3 space-y-1">
      {navItems.map((item) => {
        const active = pathname === item.href || pathname.startsWith(item.href + '/')
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? 'page' : undefined}
            className={`flex items-center gap-3 px-3 py-2 rounded-lg text-[13px] font-bold transition-colors duration-150 ${
              active ? 'bg-primary text-white' : 'text-white/70 hover:text-white hover:bg-primary'
            }`}
          >
            <item.icon className="h-4 w-4" strokeWidth={1.9} />
            <span>{item.name}</span>
          </Link>
        )
      })}
    </nav>
  )
}

export function HeaderTitle() {
  const pathname = usePathname()
  const current = navItems.find((i) => pathname === i.href || pathname.startsWith(i.href + '/'))
  const Icon = current?.icon ?? LayoutDashboard
  return (
    <div className="flex items-center gap-2 min-w-0">
      <Icon className="h-4 w-4 text-[#ff8a33] flex-shrink-0" strokeWidth={2} />
      <span className="hidden md:block text-white/60 text-xs font-semibold uppercase tracking-wider font-brand" dir="ltr">Zone Trade</span>
      <span className="hidden md:block text-white/30">/</span>
      <h1 className="text-sm font-bold text-white truncate">{current?.name ?? 'لوحة التحكم'}</h1>
    </div>
  )
}

import { redirect } from 'next/navigation'
import { UserButton, SignedIn } from '@clerk/nextjs'
import { auth } from '@clerk/nextjs/server'
import { createServerClient } from '@/lib/supabase/server'
import { getUserByClerkId } from '@/lib/services/user-service'
import DashboardShell from '@/components/shell/DashboardShell'

export default async function DashboardLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const { userId: clerkId } = await auth()

  if (!clerkId) {
    redirect('/sign-in')
  }

  // الحصول على بيانات المستخدم وحساب MT5 للتحقق من الاتصال
  const supabase = createServerClient()
  const user = await getUserByClerkId(clerkId)

  let isAgentOnline = false
  let loginNumber: number | null = null

  if (user) {
    const { data } = await supabase
      .from('mt5_accounts')
      .select('login, is_connected, last_seen_at')
      .eq('user_id', user.id)
      .eq('is_active', true)
      .single()

    const account = data as any

    if (account) {
      loginNumber = Number(account.login)
      const lastSeen = account.last_seen_at ? new Date(account.last_seen_at) : null
      isAgentOnline = account.is_connected && lastSeen ? (Date.now() - lastSeen.getTime()) < 30_000 : false
    }
  }

  return (
    <DashboardShell
      userName={user?.full_name}
      email={user?.email}
      loginNumber={loginNumber}
      isAgentOnline={isAgentOnline}
      userSlot={
        <SignedIn>
          <UserButton appearance={{ elements: { avatarBox: 'h-9 w-9 border border-outline-strong' } }} />
        </SignedIn>
      }
    >
      {children}
    </DashboardShell>
  )
}

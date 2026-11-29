import { UserProfile } from '@clerk/nextjs'

export default function SettingsPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-ink">إعدادات الحساب</h1>
        <p className="text-sm text-muted">إدارة تفاصيل حسابك الشخصي، الأمان، وكلمة المرور عبر Clerk.</p>
      </div>

      <div className="flex justify-center rounded-3xl border border-outline bg-white p-6 backdrop-blur-xl">
        <UserProfile
          appearance={{
            variables: {
              colorPrimary: '#fe6e00',
              colorBackground: '#ffffff',
              colorInputBackground: '#ffffff',
              colorInputText: '#423d38',
              colorText: '#423d38',
              colorTextSecondary: '#797067',
              colorBorder: '#e3e0dd',
            },
            elements: {
              card: 'shadow-none bg-transparent w-full max-w-none border-none p-0',
              navbar: 'hidden md:flex', // hides navigation bar if desired or keep it
              pageScrollBox: 'p-0',
            }
          }}
        />
      </div>
    </div>
  )
}

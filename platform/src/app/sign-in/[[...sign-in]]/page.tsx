import { SignIn } from '@clerk/nextjs'
import type { Metadata } from 'next'
import { ZoneTradeBrand } from '@/components/brand/ZoneTradeLogo'

export const metadata: Metadata = {
  title: 'تسجيل الدخول — Zone Trade | Magdi Yousif',
}

export default function SignInPage() {
  return (
    <div className="min-h-screen flex flex-col items-center justify-center gap-8 px-5 py-10 bg-paper">
      {/* الشعار */}
      <div className="text-center flex flex-col items-center gap-4">
        <ZoneTradeBrand tone="light" size="lg" />
        <p className="text-muted">مرحباً بعودتك</p>
      </div>

      {/* Clerk SignIn Component */}
      <SignIn
        appearance={{
          variables: {
            colorPrimary: '#fe6e00',
            colorBackground: '#ffffff',
            colorText: '#423d38',
            colorTextSecondary: '#797067',
            colorInputBackground: '#ffffff',
            colorInputText: '#423d38',
            borderRadius: '6px',
            fontFamily: 'ui-sans-serif, system-ui, sans-serif',
          },
          elements: {
            card: {
              background: '#ffffff',
              border: '1px solid #e3e0dd',
              borderRadius: '12px',
              boxShadow: '0 4px 12px rgba(0,0,0,0.12)',
            },
          },
        }}
      />
    </div>
  )
}

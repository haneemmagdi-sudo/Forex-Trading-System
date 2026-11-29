import { SignUp } from '@clerk/nextjs'
import type { Metadata } from 'next'
import { ZoneTradeBrand } from '@/components/brand/ZoneTradeLogo'

export const metadata: Metadata = {
  title: 'إنشاء حساب — Zone Trade | Magdi Yousif',
}

export default function SignUpPage() {
  return (
    <div className="min-h-screen flex flex-col items-center justify-center gap-8 px-5 py-10 bg-paper">
      {/* الشعار */}
      <div className="text-center flex flex-col items-center gap-4">
        <ZoneTradeBrand tone="light" size="lg" />
        <p className="text-muted">أنشئ حسابك وابدأ التجربة المجانية لمدة <span className="text-primary font-bold">30 يوماً</span></p>
      </div>

      {/* Clerk SignUp Component */}
      <SignUp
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

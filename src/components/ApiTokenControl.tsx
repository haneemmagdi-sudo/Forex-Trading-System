import { useState, type FormEvent } from 'react';
import { getApiToken, setApiToken } from '../utils/auth';

export default function ApiTokenControl() {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState('');
  const [saved, setSaved] = useState(() => Boolean(getApiToken()));

  const store = (token: string) => {
    setApiToken(token);
    setSaved(Boolean(getApiToken()));
    setValue('');
    setOpen(false);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (value.trim()) store(value);
  };

  return (
    <div className="relative shrink-0">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className={`flex items-center gap-1.5 px-2.5 sm:px-3 h-8 rounded-md border text-xs font-semibold whitespace-nowrap transition-colors ${
          saved
            ? 'bg-[#00c758]/15 border-[#00c758]/35 text-[#86efac]'
            : 'bg-white/10 border-white/15 text-white/90 hover:bg-primary hover:border-primary hover:text-white'
        }`}
      >
        <span aria-hidden="true">🔑</span>
        <span className="hidden sm:inline">{saved ? 'رمز الدخول محفوظ' : 'أدخل رمز الدخول'}</span>
        <span className="sm:hidden">{saved ? 'محفوظ' : 'الرمز'}</span>
      </button>

      {open && (
        <form
          onSubmit={submit}
          className="absolute left-0 top-full mt-2 w-64 sm:w-72 max-w-[calc(100vw-4.5rem)] z-40 bg-white text-ink border border-outline rounded-xl p-3.5 shadow-xl space-y-2.5"
        >
          <label className="block text-xs font-semibold text-ink">
            رمز الدخول (قيمة API_TOKEN في ملف .env)
            <input
              type="password"
              dir="ltr"
              autoComplete="off"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              className="mt-1.5 w-full bg-surface-soft border border-outline-strong rounded-md px-2.5 py-1.5 text-ink font-mono text-xs focus:border-primary focus:outline-none"
            />
          </label>
          <div className="flex items-center gap-2">
            <button type="submit" className="px-3 py-1.5 rounded-md bg-primary hover:bg-primary-strong text-white text-xs font-semibold transition-colors">
              حفظ
            </button>
            {saved && (
              <button type="button" onClick={() => store('')} className="px-3 py-1.5 rounded-md bg-surface-soft hover:bg-outline text-ink text-xs font-medium transition-colors">
                حذف الرمز
              </button>
            )}
          </div>
          <p className="text-[11px] text-muted">يُحفظ في هذا المتصفح فقط.</p>
        </form>
      )}
    </div>
  );
}

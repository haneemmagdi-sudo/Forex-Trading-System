'use client'

import { useEffect, useState } from 'react';

/**
 * Live local-time clock for the shell header.
 * Uses the viewer's own time zone (Intl), ticks every second, and aligns the
 * tick to the second boundary. Click toggles 12h / 24h.
 */
export default function LocalClock() {
  // Rendered on the server too: start empty and fill in after mount so the
  // server HTML (server time zone) never disagrees with the browser.
  const [now, setNow] = useState<Date | null>(null);
  const [twelve, setTwelve] = useState(false);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let first = true;
    const tick = () => {
      if (first) {
        first = false;
        try {
          setTwelve(localStorage.getItem('zt-clock-12h') === '1');
        } catch {
          /* storage unavailable */
        }
      }
      setNow(new Date());
      timer = setTimeout(tick, 1000 - (Date.now() % 1000));
    };
    timer = setTimeout(tick, 0);
    return () => clearTimeout(timer);
  }, []);

  const toggle = () => {
    setTwelve(v => {
      try {
        localStorage.setItem('zt-clock-12h', v ? '0' : '1');
      } catch {
        /* storage unavailable: keep in memory only */
      }
      return !v;
    });
  };

  if (!now) {
    return (
      <div className="flex items-center gap-3 px-3 py-1 text-white" aria-hidden="true">
        <span className="font-mono text-lg font-bold tabular-nums tracking-wide text-white/40" dir="ltr">--:--:--</span>
      </div>
    );
  }

  const time = new Intl.DateTimeFormat('en-GB', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: twelve,
  }).format(now);
  const [clock, meridiem] = twelve ? time.split(' ') : [time, ''];

  const date = new Intl.DateTimeFormat('ar-EG-u-nu-latn', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  }).format(now);

  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const offset =
    new Intl.DateTimeFormat('en-GB', { timeZoneName: 'shortOffset' })
      .formatToParts(now)
      .find(p => p.type === 'timeZoneName')?.value ?? '';

  return (
    <button
      type="button"
      onClick={toggle}
      title={`التوقيت المحلي — ${zone} (${offset}) — اضغط لتبديل 12/24 ساعة`}
      aria-label={`الوقت المحلي ${time}`}
      className="group flex items-center gap-3 rounded-lg px-3 py-1 text-white hover:bg-white/10 transition-colors"
    >
      <span className="relative flex h-2 w-2" aria-hidden="true">
        <span className="absolute inline-flex h-full w-full rounded-full bg-[#ff8a33] opacity-60 animate-ping" />
        <span className="relative inline-flex h-2 w-2 rounded-full bg-[#ff8a33]" />
      </span>
      <span className="flex flex-col items-start leading-none" dir="ltr">
        <span className="font-mono text-lg font-bold tabular-nums tracking-wide">
          {clock}
          {meridiem && <span className="ms-1 text-xs font-semibold text-[#ff8a33]">{meridiem}</span>}
        </span>
      </span>
      <span className="hidden lg:flex flex-col items-start leading-tight border-s border-white/15 ps-3">
        <span className="text-xs font-semibold text-white/90">{date}</span>
        <span className="text-[11px] text-white/60" dir="ltr">
          {zone.replace('_', ' ')} · {offset}
        </span>
      </span>
    </button>
  );
}

import { useId } from 'react';

/**
 * Zone Trade mark.
 * A price path draws a "Z" through a supply/demand zone (the translucent band):
 * entry at the top, reversal through the zone, exit on the lower bar with an
 * entry marker. Orange family only, per the Command Center design system.
 */
export function ZoneTradeMark({ size = 40, className = '' }: { size?: number; className?: string }) {
  const id = useId().replace(/:/g, '');
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      role="img"
      aria-label="Zone Trade"
      className={className}
      xmlns="http://www.w3.org/2000/svg"
    >
      <defs>
        <linearGradient id={`zt-bg-${id}`} x1="8" y1="4" x2="58" y2="62" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#ff8a1f" />
          <stop offset="0.55" stopColor="#fe6e00" />
          <stop offset="1" stopColor="#e65f00" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="15" fill={`url(#zt-bg-${id})`} />
      <rect x="1" y="1" width="62" height="62" rx="14" fill="none" stroke="#ffffff" strokeOpacity="0.28" strokeWidth="1.2" />
      {/* the zone */}
      <rect x="9" y="26" width="46" height="14" rx="3" fill="#ffffff" fillOpacity="0.24" />
      <path d="M9 26h46M9 40h46" stroke="#ffffff" strokeOpacity="0.55" strokeWidth="1" strokeDasharray="2.5 3" />
      {/* the Z price path */}
      <path
        d="M16 19.5H46L18 44.5H44"
        fill="none"
        stroke="#ffffff"
        strokeWidth="5.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {/* exit arrow */}
      <path d="M41 38.5L50 44.5L41 50.5Z" fill="#ffffff" />
      {/* entry marker */}
      <circle cx="16" cy="19.5" r="3" fill="#ffb74d" stroke="#ffffff" strokeWidth="1.6" />
    </svg>
  );
}

/**
 * Wordmark lock-up: ZONE TRADE (brand font) over MAGDI YOUSIF.
 * tone="shell" for the dark glass shell, tone="light" for the light workspace.
 */
export function ZoneTradeBrand({
  tone = 'shell',
  size = 'md',
  showMark = true,
}: {
  tone?: 'shell' | 'light';
  size?: 'sm' | 'md' | 'lg' | 'xl';
  showMark?: boolean;
}) {
  const dims = {
    sm: { mark: 32, markClass: '', word: 'text-base', owner: 'text-[11px] tracking-[0.28em]', gap: 'gap-2.5' },
    md: { mark: 40, markClass: '', word: 'text-xl', owner: 'text-[11px] tracking-[0.3em]', gap: 'gap-3' },
    lg: { mark: 56, markClass: '', word: 'text-3xl', owner: 'text-xs tracking-[0.34em]', gap: 'gap-4' },
    xl: { mark: 72, markClass: 'w-12 h-12 sm:w-[72px] sm:h-[72px]', word: 'text-[1.4rem] sm:text-5xl md:text-6xl', owner: 'text-[11px] sm:text-sm tracking-[0.22em] sm:tracking-[0.4em]', gap: 'gap-2.5 sm:gap-5' },
  }[size];

  const zone = tone === 'shell' ? 'text-white' : 'text-ink';
  const trade = tone === 'shell' ? 'text-[#ff8a33]' : 'text-primary';
  const owner = tone === 'shell' ? 'text-white/70' : 'text-muted';

  return (
    <div className={`flex items-center ${dims.gap} min-w-0`} dir="ltr">
      {showMark && <ZoneTradeMark size={dims.mark} className={`flex-shrink-0 ${dims.markClass}`} />}
      <div className="min-w-0 leading-none">
        <div className={`font-brand font-extrabold tracking-tight ${dims.word} ${zone} whitespace-nowrap`}>
          ZONE<span className={trade}>TRADE</span>
        </div>
        <div className={`mt-1.5 font-brand font-semibold uppercase ${dims.owner} ${owner} whitespace-nowrap`}>
          Magdi Yousif
        </div>
      </div>
    </div>
  );
}

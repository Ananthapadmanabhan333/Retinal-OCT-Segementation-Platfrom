import { useId } from "react";

/** DICNN retinal-wave brand mark matching the deep-navy & violet identity. */
export function BrandMark({ size = 32 }: { size?: number }) {
  const id = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true" className="shrink-0">
      <defs>
        <linearGradient id={`${id}-bg`} x1="0" y1="0" x2="36" y2="36" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#262463" />
          <stop offset="100%" stopColor="#121336" />
        </linearGradient>
        <linearGradient id={`${id}-w1`} x1="4" y1="14" x2="32" y2="14" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#C4B5FD" />
          <stop offset="48%" stopColor="#8B5CF6" />
          <stop offset="100%" stopColor="#38BDF8" />
        </linearGradient>
        <linearGradient id={`${id}-w2`} x1="4" y1="22" x2="32" y2="22" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#A78BFA" />
          <stop offset="55%" stopColor="#7028E8" />
          <stop offset="100%" stopColor="#E879F9" />
        </linearGradient>
      </defs>
      <rect width="36" height="36" rx="10" fill={`url(#${id}-bg)`} stroke="rgba(167,139,250,0.28)" strokeWidth="1" />
      <path d="M5 17C9.5 11.2 13.8 11.2 18 15.2C22.2 19.2 26.5 11.5 31 16" stroke={`url(#${id}-w1)`} strokeWidth="2.5" strokeLinecap="round" />
      <path d="M5 21.2C9.5 16.2 13.8 16.2 18 19.8C22.2 23.4 26.5 16.2 31 20.2" stroke={`url(#${id}-w2)`} strokeWidth="2.1" strokeLinecap="round" opacity="0.92" />
      <path d="M7.5 25C11.5 21.5 15 21.5 18 23.8C21 26 25 21.5 28.5 24.4" stroke="#8B5CF6" strokeWidth="1.5" strokeLinecap="round" opacity="0.58" />
    </svg>
  );
}

export function Wordmark({ compact = false, dark = true }: { compact?: boolean; dark?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <BrandMark size={compact ? 30 : 32} />
      {!compact && (
        <div className="leading-tight">
          <div className={`text-[17px] font-bold tracking-tight ${dark ? "text-white" : "text-ink"}`}>DICNN</div>
          <div className={`text-[10px] font-medium tracking-wide ${dark ? "text-[#9A9BC4]" : "text-muted"}`}>
            Dynamic Interactive CNN
          </div>
        </div>
      )}
    </div>
  );
}

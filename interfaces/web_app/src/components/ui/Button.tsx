import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Spinner } from "./Feedback";

type Variant = "primary" | "secondary" | "ghost" | "danger" | "viewer" | "soft";
type Size = "sm" | "md" | "lg";

const VARIANTS: Record<Variant, string> = {
  primary:
    "dicnn-violet-btn text-white border border-violet-strong/20 disabled:bg-none disabled:bg-faint/60 disabled:shadow-none disabled:border-transparent active:scale-[0.98]",
  secondary:
    "bg-surface text-ink border border-line-strong hover:bg-lavender/50 hover:border-violet/30 hover:text-violet-strong disabled:text-faint shadow-[0_1px_2px_rgba(16,17,47,0.04)] active:scale-[0.98]",
  soft:
    "bg-lavender text-violet hover:bg-violet/15 border border-violet/15 disabled:opacity-50 active:scale-[0.98]",
  ghost:
    "bg-transparent text-ink-2 border border-transparent hover:bg-wash hover:text-ink disabled:text-faint",
  danger:
    "bg-surface text-danger border border-danger/35 hover:bg-danger-wash disabled:text-faint active:scale-[0.98]",
  viewer:
    "bg-transparent text-viewer-text border border-transparent hover:bg-white/10 aria-pressed:bg-violet/25 aria-pressed:border-violet/60 aria-pressed:text-white disabled:text-viewer-muted",
};

const SIZES: Record<Size, string> = {
  sm: "h-8 px-3 text-xs gap-1.5 rounded-lg",
  md: "h-9 px-4 text-sm gap-2 rounded-lg",
  lg: "h-10 px-5 text-sm gap-2 rounded-xl",
};

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: Size;
  busy?: boolean;
  icon?: ReactNode;
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", busy = false, icon, className = "", children, disabled, type = "button", ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={`inline-flex shrink-0 cursor-pointer items-center justify-center font-medium whitespace-nowrap transition-all duration-150 disabled:cursor-not-allowed ${VARIANTS[variant]} ${SIZES[size]} ${className}`}
      {...rest}
    >
      {busy ? <Spinner size={14} /> : icon}
      {children}
    </button>
  );
});

export function IconButton({
  label,
  children,
  variant = "ghost",
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; variant?: Variant }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={`inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg transition-all duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${VARIANTS[variant]} ${className}`}
      {...rest}
    >
      {children}
    </button>
  );
}

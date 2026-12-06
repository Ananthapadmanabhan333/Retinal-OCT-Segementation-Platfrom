import { forwardRef, useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";

const CONTROL =
  "w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink placeholder:text-faint transition-all " +
  "hover:border-violet/40 focus-visible:border-violet focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-violet/15 " +
  "disabled:bg-wash disabled:text-muted aria-invalid:border-danger aria-invalid:ring-danger/20";

export function Field({ label, hint, error, children, htmlFor, optional }: {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | null;
  children: ReactNode;
  htmlFor?: string;
  optional?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={htmlFor} className="text-xs font-semibold text-ink">
        {label}
        {optional && <span className="ml-1.5 font-normal text-muted">optional</span>}
      </label>
      {children}
      {error ? (
        <p className="text-xs font-medium text-danger" role="alert">
          {error}
        </p>
      ) : (
        hint && <p className="text-xs text-muted">{hint}</p>
      )}
    </div>
  );
}

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }>(function Input(
  { className = "", invalid, ...rest },
  ref,
) {
  return <input ref={ref} aria-invalid={invalid || undefined} className={`${CONTROL} h-9 ${className}`} {...rest} />;
});

export function Textarea({ className = "", invalid, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & { invalid?: boolean }) {
  return <textarea aria-invalid={invalid || undefined} className={`${CONTROL} min-h-20 py-2 leading-snug ${className}`} {...rest} />;
}

export function Select({ className = "", children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={`${CONTROL} h-9 pr-8 ${className}`} {...rest}>
      {children}
    </select>
  );
}

export function Checkbox({ label, description, className = "", dark = false, ...rest }: InputHTMLAttributes<HTMLInputElement> & {
  label: ReactNode;
  description?: ReactNode;
  dark?: boolean;
}) {
  const id = useId();
  return (
    <div className={`flex items-start gap-2.5 ${className}`}>
      <input id={id} type="checkbox" className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer rounded accent-violet" {...rest} />
      <label htmlFor={id} className={`cursor-pointer text-sm ${dark ? "text-viewer-text" : "text-ink"}`}>
        {label}
        {description && <span className={`block text-xs ${dark ? "text-viewer-muted" : "text-muted"}`}>{description}</span>}
      </label>
    </div>
  );
}

export function Switch({ checked, onChange, label, dark = false, disabled }: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  dark?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
        checked ? "bg-violet" : dark ? "bg-viewer-line" : "bg-line-strong"
      }`}
    >
      <span className={`inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${checked ? "translate-x-4.5" : "translate-x-0.5"}`} />
    </button>
  );
}

export function Slider({ label, value, min, max, step, onChange, format, dark = false }: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
  format?: (value: number) => string;
  dark?: boolean;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between">
        <label htmlFor={id} className={`text-xs font-medium ${dark ? "text-viewer-text" : "text-ink"}`}>
          {label}
        </label>
        <span className={`tabular text-xs font-semibold ${dark ? "text-viewer-text" : "text-violet"}`}>{format ? format(value) : value}</span>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-1.5 w-full cursor-pointer rounded-full accent-violet"
      />
    </div>
  );
}

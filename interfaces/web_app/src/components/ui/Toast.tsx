import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, OctagonAlert, X } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { useUiStore } from "@/stores/uiStore";

type Toast = { id: number; tone: "success" | "danger"; message: string };
const ToastContext = createContext<{ notify: (message: string, tone?: Toast["tone"]) => void } | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const pushNotification = useUiStore((s) => s.pushNotification);
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const notify = useCallback(
    (message: string, tone: Toast["tone"] = "success") => {
      const id = Date.now() + Math.random();
      setToasts((t) => [...t.slice(-3), { id, tone, message }]);
      pushNotification({ message, tone });
      window.setTimeout(() => dismiss(id), tone === "danger" ? 9000 : 4500);
    },
    [dismiss, pushNotification],
  );
  const value = useMemo(() => ({ notify }), [notify]);
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed right-5 bottom-5 z-[60] flex w-84 flex-col gap-2">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: 12, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 6, scale: 0.96 }}
              transition={{ duration: 0.18 }}
              className="pointer-events-auto flex items-start gap-2.5 rounded-xl border border-white/10 bg-navy px-4 py-3 text-sm text-white shadow-pop"
            >
              {t.tone === "success" ? (
                <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-[#34D399]" />
              ) : (
                <OctagonAlert size={16} className="mt-0.5 shrink-0 text-[#FB7185]" />
              )}
              <span className="flex-1 leading-snug">{t.message}</span>
              <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="cursor-pointer text-white/60 transition-colors hover:text-white">
                <X size={14} />
              </button>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast outside ToastProvider");
  return ctx;
}

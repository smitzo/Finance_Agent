import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { useToast } from "../../context/ToastContext";

const toneClass = {
  success: "border-emerald-200 bg-white text-slate-800 dark:border-emerald-400/25 dark:bg-forest-900 dark:text-emerald-50",
  info: "border-sky-200 bg-white text-slate-800 dark:border-sky-400/25 dark:bg-forest-900 dark:text-sky-50",
  error: "border-rose-200 bg-white text-slate-800 dark:border-rose-400/25 dark:bg-forest-900 dark:text-rose-50",
};

const icons = {
  success: <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-300" />,
  info: <Info className="h-4 w-4 shrink-0 text-sky-600 dark:text-sky-300" />,
  error: <AlertCircle className="h-4 w-4 shrink-0 text-rose-600 dark:text-rose-300" />,
};

export function ToastViewport() {
  const { toasts, dismissToast } = useToast();
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[70] grid w-[min(380px,calc(100vw-32px))] gap-2" aria-live="polite" role="status">
      {toasts.map((toast) => (
        <div key={toast.id} className={`pointer-events-auto flex items-start gap-3 rounded-xl border px-4 py-3 text-sm shadow-xl shadow-slate-900/10 ${toneClass[toast.tone]}`}>
          {icons[toast.tone]}
          <span className="flex-1 leading-5">{toast.message}</span>
          <button onClick={() => dismissToast(toast.id)} aria-label="Dismiss notification" className="rounded-md text-slate-400 hover:text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
      ))}
    </div>
  );
}

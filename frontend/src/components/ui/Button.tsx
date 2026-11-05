import { LoaderCircle } from "lucide-react";
import type React from "react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "accent";
type ButtonSize = "sm" | "md" | "lg" | "icon";

const variants: Record<ButtonVariant, string> = {
  primary: "bg-[#173b33] text-white shadow-sm hover:bg-[#245447] dark:bg-[#d8ff5f] dark:text-[#07110f] dark:hover:bg-[#e5ff93]",
  accent: "bg-[#d8ff5f] text-[#07110f] shadow-sm hover:bg-[#e5ff93]",
  secondary: "border border-slate-200 bg-white text-slate-800 hover:bg-slate-50 dark:border-white/10 dark:bg-white/[0.06] dark:text-white dark:hover:bg-white/[0.1]",
  ghost: "text-slate-600 hover:bg-slate-100 hover:text-slate-950 dark:text-zinc-300 dark:hover:bg-white/10 dark:hover:text-white",
  danger: "border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-400/25 dark:bg-rose-400/10 dark:text-rose-200 dark:hover:bg-rose-400/15",
};

const sizes: Record<ButtonSize, string> = {
  sm: "h-8 gap-1.5 rounded-lg px-3 text-xs",
  md: "h-10 gap-2 rounded-xl px-4 text-sm",
  lg: "h-12 gap-2 rounded-xl px-6 text-sm",
  icon: "h-10 w-10 rounded-xl text-sm",
};

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: ReactNode;
  loading?: boolean;
};

export const focusRing =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2 focus-visible:ring-offset-white dark:focus-visible:ring-[#d8ff5f] dark:focus-visible:ring-offset-[#07100e]";

export function Button({ className = "", variant = "primary", size = "md", icon, loading = false, disabled, children, type = "button", ...props }: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={`inline-flex shrink-0 items-center justify-center font-medium transition disabled:cursor-not-allowed disabled:opacity-55 ${focusRing} ${sizes[size]} ${variants[variant]} ${className}`}
      {...props}
    >
      {loading ? <LoaderCircle className="h-4 w-4 animate-spin" /> : icon}
      {children}
    </button>
  );
}

type LinkButtonProps = React.AnchorHTMLAttributes<HTMLAnchorElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: ReactNode;
};

/** An anchor styled as a button, for navigation actions. */
export function LinkButton({ className = "", variant = "primary", size = "md", icon, children, ...props }: LinkButtonProps) {
  return (
    <a className={`inline-flex shrink-0 items-center justify-center font-medium transition ${focusRing} ${sizes[size]} ${variants[variant]} ${className}`} {...props}>
      {icon}
      {children}
    </a>
  );
}

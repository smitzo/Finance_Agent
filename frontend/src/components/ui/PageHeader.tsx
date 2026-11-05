import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import { focusRing } from "./Button";

type PageHeaderProps = {
  eyebrow?: string;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  back?: { href: string; label: string };
  meta?: ReactNode;
};

export function PageHeader({ eyebrow, title, description, actions, back, meta }: PageHeaderProps) {
  return (
    <header className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
      <div className="min-w-0">
        {back ? (
          <a href={back.href} className={`mb-3 inline-flex items-center gap-1.5 rounded-md text-xs font-medium text-slate-500 hover:text-slate-900 dark:text-zinc-400 dark:hover:text-white ${focusRing}`}>
            <ArrowLeft className="h-3.5 w-3.5" /> {back.label}
          </a>
        ) : null}
        {eyebrow ? <p className="text-[11px] font-bold uppercase tracking-[0.2em] text-emerald-700 dark:text-[#d8ff5f]">{eyebrow}</p> : null}
        <h1 className="mt-1.5 break-words text-2xl font-semibold tracking-[-0.02em] text-slate-950 dark:text-white md:text-[28px]">{title}</h1>
        {description ? <p className="mt-1.5 max-w-3xl text-sm leading-6 text-slate-500 dark:text-zinc-400">{description}</p> : null}
        {meta ? <div className="mt-3 flex flex-wrap items-center gap-2">{meta}</div> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

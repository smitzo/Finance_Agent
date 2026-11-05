import type { HTMLAttributes, ReactNode } from "react";

export function Card({ className = "", ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <section
      className={`rounded-2xl border border-slate-200/90 bg-white shadow-sm shadow-slate-200/40 dark:border-white/10 dark:bg-white/[0.04] dark:shadow-none ${className}`}
      {...props}
    />
  );
}

type CardHeaderProps = Omit<HTMLAttributes<HTMLDivElement>, "title"> & {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
};

export function CardHeader({ className = "", title, description, actions, children, ...props }: CardHeaderProps) {
  return (
    <div className={`flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-4 dark:border-white/10 ${className}`} {...props}>
      {title || description ? (
        <div className="min-w-0">
          {title ? <h2 className="text-sm font-semibold text-slate-900 dark:text-white">{title}</h2> : null}
          {description ? <p className="mt-0.5 text-xs text-slate-500 dark:text-zinc-400">{description}</p> : null}
        </div>
      ) : null}
      {children}
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function CardBody({ className = "", ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={`p-5 ${className}`} {...props} />;
}

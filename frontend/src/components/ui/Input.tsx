import { forwardRef, useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";

type FieldShellProps = {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  required?: boolean;
  htmlFor: string;
  children: ReactNode;
  className?: string;
};

export function FieldShell({ label, hint, error, required, htmlFor, children, className = "" }: FieldShellProps) {
  return (
    <div className={`grid content-start gap-1.5 ${className}`}>
      <label htmlFor={htmlFor} className="text-xs font-semibold text-slate-700 dark:text-zinc-200">
        {label}
        {required ? <span className="ml-0.5 text-rose-500" aria-hidden>*</span> : null}
      </label>
      {children}
      {error ? (
        <span id={`${htmlFor}-error`} className="text-xs text-rose-600 dark:text-rose-300">{error}</span>
      ) : hint ? (
        <span className="text-xs text-slate-500 dark:text-zinc-400">{hint}</span>
      ) : null}
    </div>
  );
}

export const fieldClass =
  "h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-950 outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-400 aria-[invalid=true]:border-rose-400 dark:border-white/10 dark:bg-white/[0.05] dark:text-white dark:placeholder:text-zinc-500 dark:focus:border-[#d8ff5f]/60 dark:focus:ring-[#d8ff5f]/15 dark:disabled:bg-white/[0.02]";

type BaseProps = { label: string; hint?: ReactNode; error?: string | null; wrapperClassName?: string };

type InputProps = InputHTMLAttributes<HTMLInputElement> & BaseProps;

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hint, error, className = "", wrapperClassName, id, required, ...props },
  ref,
) {
  const autoId = useId();
  const fieldId = id ?? autoId;
  return (
    <FieldShell label={label} hint={hint} error={error} required={required} htmlFor={fieldId} className={wrapperClassName}>
      <input
        ref={ref}
        id={fieldId}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${fieldId}-error` : undefined}
        className={`${fieldClass} ${className}`}
        {...props}
      />
    </FieldShell>
  );
});

type NumberInputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "type"> &
  BaseProps & {
    value: number | null | undefined;
    onValueChange: (value: number | null) => void;
  };

/** Number field that keeps an empty value as `null` instead of 0. */
export function NumberInput({ value, onValueChange, ...props }: NumberInputProps) {
  return (
    <Input
      type="number"
      inputMode="decimal"
      value={value ?? ""}
      onChange={(event) => onValueChange(event.target.value === "" ? null : Number(event.target.value))}
      {...props}
    />
  );
}

type TextareaProps = TextareaHTMLAttributes<HTMLTextAreaElement> & BaseProps;

export function Textarea({ label, hint, error, className = "", wrapperClassName, id, required, ...props }: TextareaProps) {
  const autoId = useId();
  const fieldId = id ?? autoId;
  return (
    <FieldShell label={label} hint={hint} error={error} required={required} htmlFor={fieldId} className={wrapperClassName}>
      <textarea id={fieldId} required={required} aria-invalid={error ? true : undefined} className={`${fieldClass} h-auto min-h-24 resize-y py-2.5 ${className}`} {...props} />
    </FieldShell>
  );
}

type SelectProps = SelectHTMLAttributes<HTMLSelectElement> & BaseProps;

export function Select({ label, hint, error, className = "", wrapperClassName, id, required, children, ...props }: SelectProps) {
  const autoId = useId();
  const fieldId = id ?? autoId;
  return (
    <FieldShell label={label} hint={hint} error={error} required={required} htmlFor={fieldId} className={wrapperClassName}>
      <select id={fieldId} required={required} aria-invalid={error ? true : undefined} className={`${fieldClass} pr-8 ${className}`} {...props}>
        {children}
      </select>
    </FieldShell>
  );
}

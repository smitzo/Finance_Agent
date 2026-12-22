import { Mail } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { Button } from "../../components/ui/Button";

const field = `mt-1.5 w-full rounded-xl border border-white/10 bg-forest-950/60 px-3.5 py-2.5 text-sm text-white placeholder:text-white/30 transition hover:border-white/20 focus:border-accent/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40`;

/** A feedback draft that opens in the visitor's own email app, addressed to the team. */
export function FeedbackForm({ to }: { to: string }) {
  const id = useId();
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (message.trim().length < 3) {
      setError("Write a few words so we know what to look at.");
      return;
    }
    setError(null);
    const subject = `FreightFlow feedback${name.trim() ? ` from ${name.trim()}` : ""}`;
    const body = `${message.trim()}\n\n${name.trim() ? `${name.trim()}\n` : ""}`;
    window.location.href = `mailto:${to}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  }

  return (
    <form onSubmit={submit} noValidate className="grid gap-4 rounded-2xl border border-white/[0.08] bg-white/[0.03] p-6 sm:p-7">
      <label className="block text-sm font-medium text-white/80" htmlFor={`${id}-name`}>
        Name <span className="font-normal text-white/40">(optional)</span>
        <input id={`${id}-name`} className={field} value={name} maxLength={120} autoComplete="name" onChange={(event) => setName(event.target.value)} />
      </label>
      <label className="block text-sm font-medium text-white/80" htmlFor={`${id}-message`}>
        Feedback
        <textarea
          id={`${id}-message`}
          required
          rows={5}
          maxLength={4000}
          className={`${field} resize-y`}
          value={message}
          placeholder="What worked, what didn't, or what you'd need before using it with your carriers."
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : `${id}-note`}
          onChange={(event) => setMessage(event.target.value)}
        />
      </label>
      {error ? <p id={`${id}-error`} role="alert" className="text-sm text-rose-300">{error}</p> : null}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p id={`${id}-note`} className="text-xs text-white/45">Opens your email app with this note addressed to {to}.</p>
        <Button type="submit" variant="accent" icon={<Mail className="h-4 w-4" />}>Email feedback</Button>
      </div>
    </form>
  );
}

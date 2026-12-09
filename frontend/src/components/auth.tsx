/* Building blocks shared by the sign-up, sign-in and password pages. */
import { Eye, EyeOff, MailCheck } from "lucide-react";
import { forwardRef, useEffect, useRef, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card } from "@/components/ui";
import { checkPassword } from "@/lib/password";
import { cn, errorMessage } from "@/lib/utils";

export function AuthLayout({ title, subtitle, children, footer, wide }: { title: string; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  return (
    <div className={cn("mx-auto flex w-full flex-col px-4 py-10 sm:py-14 animate-fade-in", wide ? "max-w-[760px]" : "max-w-[460px]")}>
      <h1 className="text-[26px] font-bold tracking-tight">{title}</h1>
      {subtitle && <p className="mt-2 text-sm leading-relaxed text-fg-2">{subtitle}</p>}
      <div className="mt-7">{children}</div>
      {footer && <div className="mt-5 text-center text-[13.5px] text-fg-2">{footer}</div>}
    </div>
  );
}

export const PasswordInput = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function PasswordInput({ className, ...props }, ref) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="relative">
      <input ref={ref} type={visible ? "text" : "password"} {...props}
        className={cn("h-10 w-full rounded-control border border-border bg-surface pl-3.5 pr-11 text-sm text-fg placeholder:text-muted transition-colors " +
          "hover:border-muted focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20", className)} />
      <button type="button" onClick={() => setVisible((v) => !v)} aria-label={visible ? "Hide password" : "Show password"}
        className="absolute right-1 top-1 flex h-8 w-9 items-center justify-center rounded-md text-muted hover:text-fg">
        {visible ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
      </button>
    </div>
  );
});

export function PasswordStrength({ password, email, name }: { password: string; email?: string; name?: string }) {
  if (!password) return <p className="text-[12.5px] text-muted">At least 8 characters, using three of: lowercase, uppercase, numbers, symbols.</p>;
  const c = checkPassword(password, email, name);
  const tone = !c.ok ? "bg-danger" : c.score >= 3 ? "bg-accent" : "bg-warn";
  return (
    <div aria-live="polite">
      <div className="flex gap-1" aria-hidden>
        {[0, 1, 2, 3].map((i) => <span key={i} className={cn("h-1 flex-1 rounded-full transition-colors", i < Math.max(1, c.score) ? tone : "bg-elevated")} />)}
      </div>
      <p className={cn("mt-1.5 text-[12.5px]", c.ok ? "text-fg-2" : "text-danger")}>{c.label}{c.problem ? ` - ${c.problem}` : ""}</p>
    </div>
  );
}

export function RoleCard({ icon, title, text, to, points }: { icon: ReactNode; title: string; text: string; to: string; points: string[] }) {
  return (
    <Link to={to} className="group block focus-visible:outline-none">
      <Card className="h-full p-6 transition-all duration-150 group-hover:-translate-y-0.5 group-hover:border-accent/60 group-focus-visible:border-accent">
        <span className="flex h-11 w-11 items-center justify-center rounded-control bg-accent/10 text-accent">{icon}</span>
        <h2 className="mt-4 text-lg font-semibold">{title}</h2>
        <p className="mt-1.5 text-[13.5px] leading-relaxed text-fg-2">{text}</p>
        <ul className="mt-4 space-y-1.5 text-[13px] text-fg-2">
          {points.map((p) => <li key={p} className="flex gap-2"><span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-accent" aria-hidden />{p}</li>)}
        </ul>
        <p className="mt-5 text-sm font-medium text-accent group-hover:text-accent-hover">Continue</p>
      </Card>
    </Link>
  );
}

export function DeliveryNotice({ note }: { note?: string }) {
  if (!note) return null;
  return <Alert tone="warn" title="Development email">{note}</Alert>;
}

/** Six-digit email code entry with resend. */
export function CodeVerification({ email, onVerify, onResend, deliveryNote, purposeText }: {
  email: string; onVerify: (code: string) => Promise<void>; onResend: () => Promise<string | undefined>; deliveryNote?: string; purposeText: string;
}) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(deliveryNote);
  const [resent, setResent] = useState(false);
  const [cooldown, setCooldown] = useState(30);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  const submit = async (value: string) => {
    if (!/^\d{6}$/.test(value)) { setError("Enter the 6-digit code."); return; }
    setBusy(true); setError(null);
    try { await onVerify(value); } catch (e) { setError(errorMessage(e)); setCode(""); input.current?.focus(); } finally { setBusy(false); }
  };
  const resend = async () => {
    setError(null);
    try { setNote(await onResend()); setResent(true); setCooldown(60); } catch (e) { setError(errorMessage(e)); }
  };

  return (
    <Card className="p-6">
      <div className="flex gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent/10 text-accent"><MailCheck className="h-5 w-5" /></span>
        <div className="text-sm leading-relaxed text-fg-2">
          <p className="font-medium text-fg">Check your email</p>
          <p>We sent a 6-digit code to <span className="text-fg">{email}</span> to {purposeText}. It expires in 15 minutes.</p>
        </div>
      </div>
      <div className="mt-5 space-y-4">
        <DeliveryNotice note={note} />
        {resent && !error && <Alert tone="success">If a sign-up is waiting for this email, a new code has been sent.</Alert>}
        {error && <Alert tone="danger">{error}</Alert>}
        <form onSubmit={(e) => { e.preventDefault(); void submit(code); }} className="space-y-4" noValidate>
          <label htmlFor="otp" className="block text-[13px] font-medium text-fg-2">Verification code</label>
          <input id="otp" ref={input} inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code}
            onChange={(e) => { const v = e.target.value.replace(/\D/g, "").slice(0, 6); setCode(v); if (v.length === 6) void submit(v); }}
            className="h-14 w-full rounded-control border border-border bg-surface text-center font-mono text-2xl tracking-[0.6em] text-fg focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20"
            placeholder="------" aria-describedby="otp-help" />
          <p id="otp-help" className="sr-only">Six digits from the email</p>
          <Button type="submit" className="w-full" loading={busy} disabled={code.length !== 6}>Verify email</Button>
        </form>
        <p className="text-center text-[13px] text-fg-2">
          Didn't get it?{" "}
          <button type="button" onClick={resend} disabled={cooldown > 0} className="text-accent hover:text-accent-hover disabled:text-muted">
            {cooldown > 0 ? `Resend in ${cooldown}s` : "Send a new code"}
          </button>
        </p>
      </div>
    </Card>
  );
}

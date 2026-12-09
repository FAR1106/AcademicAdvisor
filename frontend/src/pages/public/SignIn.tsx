import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { Building2, Check, GraduationCap, ShieldCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { z } from "zod";
import { AuthLayout, PasswordInput } from "@/components/auth";
import { Alert, Button, Card, Field, Input } from "@/components/ui";
import { homeFor, useAuth } from "@/contexts/AuthContext";
import { cn, errorMessage } from "@/lib/utils";
import { api } from "@/services/api";
import type { Portal } from "@/types";

// The demo college is whichever college is marked as the demo (named by the server), not a fixed one.
const demoScope = (portal: Portal, college?: string | null): string => ({
  student: `${college ?? "Demo college"} demo student`,
  college_admin: `${college ?? "Demo college"} demo administrator`,
  super_admin: "Demo platform admin (sees the demo college only)",
})[portal];

/** One-click sign-in to the pre-configured demo account for the selected role.
 *  The server signs in its own demo account and checks the role; no credentials are in the browser.
 *  Hidden when the server has demo access turned off (DEMO_ACCESS_ENABLED=false). */
function QuickSignIn({ portal, title }: { portal: Portal; title: string }) {
  const { demoSignIn } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const status = useQuery({ queryKey: ["demo-status"], queryFn: api.demoStatus, retry: false, staleTime: 60_000 });
  // Hide only when the server says demo access is off or this role has no demo account. While loading, or when the
  // server cannot be reached, keep the button visible (disabled) so it does not silently disappear.
  if (status.data && (!status.data.enabled || !status.data.roles[portal])) return null;
  const unavailable = status.isError ? "The server could not be reached, so demo sign-in is unavailable. Start the backend and reload." : null;

  const go = async () => {
    setBusy(true); setError(null);
    try {
      const user = await demoSignIn(portal);
      navigate(homeFor(user.role), { replace: true });
    } catch (e) {
      setError(errorMessage(e, "Quick sign-in failed."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="pt-1">
      <div className="flex items-center gap-3 text-[12px] uppercase tracking-wider text-muted" aria-hidden>
        <span className="h-px flex-1 bg-border" />or<span className="h-px flex-1 bg-border" />
      </div>
      <Button type="button" variant="outline" className="mt-3 w-full" loading={busy} onClick={go}
        disabled={status.isLoading || Boolean(unavailable)}>
        Quick demo sign-in as {title}
      </Button>
      <p className="mt-1.5 text-center text-[12px] text-muted">{unavailable ?? `${demoScope(portal, status.data?.college)}. No password needed.`}</p>
      {error && <Alert tone="danger" className="mt-3">{error}</Alert>}
    </div>
  );
}

const ROLES: { key: Portal; title: string; who: string; access: string; icon: ReactNode; emailLabel: string }[] = [
  { key: "student", title: "Student", icon: <GraduationCap className="h-5 w-5" />, emailLabel: "Institutional email",
    who: "Enrolled at a college on AcademicAdvisor.", access: "Advising chat, course explorer and prerequisites for your college." },
  { key: "college_admin", title: "College Administrator", icon: <Building2 className="h-5 w-5" />, emailLabel: "Official email",
    who: "Manages one approved college.", access: "Students, catalog datasets, models and settings for your institution." },
  { key: "super_admin", title: "Platform Super Admin", icon: <ShieldCheck className="h-5 w-5" />, emailLabel: "Authorised email",
    who: "Operates the AcademicAdvisor platform.", access: "College applications, all institutions and platform monitoring." },
];

const schema = z.object({
  email: z.string().min(1, "Enter your email").email("Enter a valid email address"),
  password: z.string().min(1, "Enter your password"),
});
type Form = z.infer<typeof schema>;

interface Problem { text: string; code?: string; role?: Portal }

function readProblem(e: unknown): Problem {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (detail && typeof detail === "object" && "message" in detail) {
    const d = detail as { message: string; code?: string; role?: Portal };
    return { text: d.message, code: d.code, role: d.role };
  }
  return { text: errorMessage(e, "Could not sign in.") };
}

export default function SignIn() {
  const { signIn } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const portal = (ROLES.find((r) => r.key === params.get("portal"))?.key ?? "student") as Portal;
  const role = ROLES.find((r) => r.key === portal)!;
  const [problem, setProblem] = useState<Problem | null>(null);
  const state = location.state as { notice?: string; from?: string } | null;
  const { register, handleSubmit, getValues, formState: { errors, isSubmitting } } = useForm<Form>({ resolver: zodResolver(schema) });

  const choose = (p: Portal) => { setProblem(null); setParams({ portal: p }, { replace: true }); };

  const onSubmit = handleSubmit(async (values) => {
    setProblem(null);
    try {
      const user = await signIn(values.email, values.password, portal);
      const from = state?.from && state.from.startsWith(homeFor(user.role)) ? state.from : homeFor(user.role);
      navigate(from, { replace: true });
    } catch (e) {
      setProblem(readProblem(e));
    }
  });

  return (
    <AuthLayout wide title="Sign in" subtitle="Choose how you use AcademicAdvisor. Your access is always decided by your account, not by the option you pick."
      footer={<>New student, or a college that wants to join? <Link to="/signup" className="text-accent hover:text-accent-hover">Sign up</Link></>}>
      <div className="grid gap-3 sm:grid-cols-3" role="radiogroup" aria-label="I am signing in as">
        {ROLES.map((r) => {
          const selected = r.key === portal;
          return (
            <button key={r.key} type="button" role="radio" aria-checked={selected} onClick={() => choose(r.key)}
              className={cn("relative rounded-card border p-4 text-left transition-colors duration-150",
                selected ? "border-accent/70 bg-accent/[0.07]" : "border-border/70 bg-card/60 hover:border-muted")}>
              <div className="flex items-center gap-2.5">
                <span className={cn("flex h-9 w-9 items-center justify-center rounded-control", selected ? "bg-accent/15 text-accent" : "bg-elevated/60 text-fg-2")}>{r.icon}</span>
                <span className="text-sm font-semibold text-fg">{r.title}</span>
                {selected && <Check className="ml-auto h-4 w-4 text-accent" aria-hidden />}
              </div>
              <p className="mt-3 text-[12.5px] leading-relaxed text-fg-2">{r.who}</p>
              <p className="mt-1 text-[12.5px] leading-relaxed text-muted">{r.access}</p>
            </button>
          );
        })}
      </div>

      <Card className="mx-auto mt-5 max-w-[460px] p-6">
        <h2 className="text-base font-semibold">{role.title} sign-in</h2>
        <form onSubmit={onSubmit} className="mt-4 space-y-4" noValidate key={portal}>
          {state?.notice && <Alert tone="success">{state.notice}</Alert>}
          {problem && (
            <Alert tone={problem.code === "registration_pending" ? "warn" : "danger"}>
              {problem.text}
              {problem.code === "wrong_portal" && problem.role && (
                <> <button type="button" className="text-accent underline-offset-2 hover:underline" onClick={() => choose(problem.role!)}>Switch to that sign-in</button></>
              )}
              {problem.code === "email_not_verified" && (
                <> <Link to={`/signup/student?verify=${encodeURIComponent(getValues("email"))}`} className="text-accent hover:underline">Enter the code</Link></>
              )}
            </Alert>
          )}
          <Field label={role.emailLabel} error={errors.email?.message}>
            {(id) => <Input id={id} type="email" autoComplete="email" autoFocus {...register("email")} />}
          </Field>
          <Field label="Password" error={errors.password?.message}>
            {(id) => <PasswordInput id={id} autoComplete="current-password" {...register("password")} />}
          </Field>
          {portal !== "super_admin" && (
            <div className="text-right"><Link to="/forgot-password" className="text-[13px] text-accent hover:text-accent-hover">Forgot password?</Link></div>
          )}
          <Button type="submit" className="w-full" loading={isSubmitting}>Sign in</Button>
          <QuickSignIn portal={portal} title={role.title} />
          {portal === "college_admin" && (
            <p className="text-center text-[12.5px] text-muted">Added by the platform administrator? Use the link in your invitation email to set your password first.</p>
          )}
          {portal === "super_admin" && (
            <p className="text-center text-[12.5px] text-muted">Super admin accounts are created by the platform operator; there is no sign-up for this role.</p>
          )}
        </form>
      </Card>
    </AuthLayout>
  );
}

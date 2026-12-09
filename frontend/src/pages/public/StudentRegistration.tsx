import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { z } from "zod";
import { AuthLayout, CodeVerification, PasswordInput, PasswordStrength } from "@/components/auth";
import { Alert, Button, Card, Field, Input, Select, Spinner } from "@/components/ui";
import { useAuth } from "@/contexts/AuthContext";
import { checkPassword } from "@/lib/password";
import { errorMessage } from "@/lib/utils";
import { api, type PublicInstitution } from "@/services/api";

const schema = z.object({
  institution_id: z.string().min(1, "Choose your college"),
  full_name: z.string().trim().min(2, "Enter your full name"),
  email: z.string().min(1, "Enter your college email").email("Enter a valid email address"),
  student_number: z.string().trim().max(60).optional(),
  password: z.string().min(1, "Choose a password"),
  confirm: z.string().min(1, "Repeat the password"),
}).refine((v) => v.password === v.confirm, { path: ["confirm"], message: "Passwords do not match" })
  .superRefine((v, ctx) => {
    const c = checkPassword(v.password, v.email, v.full_name);
    if (!c.ok) ctx.addIssue({ code: "custom", path: ["password"], message: c.problem ?? "Choose a stronger password" });
  });
type Form = z.infer<typeof schema>;

function domainOk(email: string, inst?: PublicInstitution) {
  const domain = email.split("@")[1]?.toLowerCase();
  return !inst || !domain || inst.allowed_email_domains.includes(domain);
}

export default function StudentRegistration() {
  const { acceptSession } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<{ email: string; note?: string } | null>(() => (params.get("verify") ? { email: params.get("verify")! } : null));
  const colleges = useQuery({ queryKey: ["public-institutions"], queryFn: api.publicInstitutions });
  const { register, handleSubmit, control, setError: setFieldError, formState: { errors, isSubmitting } } = useForm<Form>({ resolver: zodResolver(schema) });
  const [collegeId, email, password, fullName] = useWatch({ control, name: ["institution_id", "email", "password", "full_name"] });
  const college = colleges.data?.find((c) => String(c.id) === collegeId);

  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    if (!domainOk(v.email, college)) {
      setFieldError("email", { message: `Use your ${college!.name} email (${college!.allowed_email_domains.map((d) => "@" + d).join(", ")}).` });
      return;
    }
    if (college?.require_student_id && !v.student_number) {
      setFieldError("student_number", { message: `${college.name} requires your student ID.` });
      return;
    }
    try {
      const res = await api.registerStudent({ institution_id: Number(v.institution_id), full_name: v.full_name, email: v.email,
        password: v.password, student_number: v.student_number || undefined });
      setPending({ email: res.email, note: res.delivery_note });
    } catch (e) {
      setError(errorMessage(e, "Could not create the account."));
    }
  });

  if (pending) {
    return (
      <AuthLayout title="Verify your email" subtitle="One step left: confirm that this email address is yours.">
        <CodeVerification email={pending.email} deliveryNote={pending.note} purposeText="finish creating your student account"
          onVerify={async (code) => {
            const res = await api.verifyEmail(pending.email, code, "student");
            if (res.access_token && res.user) {
              acceptSession({ access_token: res.access_token, user: res.user });
              navigate("/app", { replace: true });
            }
          }}
          onResend={async () => (await api.resendVerification(pending.email, "student")).delivery_note} />
        <p className="mt-4 text-center text-[13px] text-fg-2">
          Wrong email? <button type="button" className="text-accent hover:text-accent-hover" onClick={() => { setPending(null); navigate("/signup/student", { replace: true }); }}>Start again</button>
        </p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Student Registration" subtitle="For students of a college already registered on AcademicAdvisor. Use the email address your college gave you."
      footer={<>Already registered? <Link to="/signin?portal=student" className="text-accent hover:text-accent-hover">Sign in</Link></>}>
      <Link to="/signup" className="-mt-3 mb-4 inline-flex items-center gap-1.5 text-[13px] text-fg-2 hover:text-fg"><ArrowLeft className="h-3.5 w-3.5" />Account types</Link>
      <Card className="p-6">
        {colleges.isLoading ? <Spinner /> : colleges.isError ? <Alert tone="danger">{errorMessage(colleges.error, "Could not load the list of colleges.")}</Alert>
          : colleges.data!.length === 0 ? (
            <Alert tone="warn" title="No colleges are open for registration yet">
              A college must be registered and approved before its students can join. <Link to="/signup/college" className="text-accent">Register your college</Link>
            </Alert>
          ) : (
            <form onSubmit={onSubmit} className="space-y-4" noValidate>
              {error && <Alert tone="danger">{error}</Alert>}
              <Field label="Full name" error={errors.full_name?.message}>
                {(id) => <Input id={id} autoComplete="name" {...register("full_name")} />}
              </Field>
              <Field label="College" error={errors.institution_id?.message}>
                {(id) => (
                  <Select id={id} defaultValue="" {...register("institution_id")}>
                    <option value="" disabled>Select your college</option>
                    {colleges.data!.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </Select>
                )}
              </Field>
              <Field label="Institutional email" error={errors.email?.message ?? (email && college && !domainOk(email, college) ? `This college accepts ${college.allowed_email_domains.map((d) => "@" + d).join(", ")}` : undefined)}
                hint={college ? `Accepted: ${college.allowed_email_domains.map((d) => "@" + d).join(", ")}` : "Choose your college first"}>
                {(id) => <Input id={id} type="email" autoComplete="email" {...register("email")} />}
              </Field>
              <Field label={college && !college.require_student_id ? "Student ID (optional)" : "Student ID"} error={errors.student_number?.message}
                hint={college?.require_student_id ? "Required by your college. Each ID can be registered once." : "Your student or registration number."}>
                {(id) => <Input id={id} autoComplete="off" {...register("student_number")} />}
              </Field>
              <Field label="Password" error={errors.password?.message}>
                {(id) => <PasswordInput id={id} autoComplete="new-password" {...register("password")} />}
              </Field>
              {!errors.password && <PasswordStrength password={password ?? ""} email={email} name={fullName} />}
              <Field label="Confirm password" error={errors.confirm?.message}>
                {(id) => <PasswordInput id={id} autoComplete="new-password" {...register("confirm")} />}
              </Field>
              <Button type="submit" className="w-full" loading={isSubmitting}>Create account</Button>
              <p className="text-center text-[12px] text-muted">We'll email you a code to confirm the address. Your email domain does not grant any administrator access.</p>
            </form>
          )}
      </Card>
    </AuthLayout>
  );
}

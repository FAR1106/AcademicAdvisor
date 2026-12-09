import { zodResolver } from "@hookform/resolvers/zod";
import { MailCheck } from "lucide-react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { z } from "zod";
import { AuthLayout, DeliveryNotice, PasswordInput, PasswordStrength } from "@/components/auth";
import { Alert, Button, Card, Field, Input } from "@/components/ui";
import { checkPassword } from "@/lib/password";
import { errorMessage } from "@/lib/utils";
import { api } from "@/services/api";

const forgotSchema = z.object({ email: z.string().min(1, "Enter your email").email("Enter a valid email address") });

export function ForgotPassword() {
  const [sent, setSent] = useState<{ message: string; note?: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<z.infer<typeof forgotSchema>>({ resolver: zodResolver(forgotSchema) });
  const onSubmit = handleSubmit(async ({ email }) => {
    setError(null);
    try {
      const res = await api.forgotPassword(email);
      setSent({ message: res.message, note: res.delivery_note });
    } catch (e) {
      setError(errorMessage(e));
    }
  });
  return (
    <AuthLayout title="Reset your password" subtitle="Enter the email you sign in with. We'll send a link to choose a new password."
      footer={<Link to="/signin" className="text-accent hover:text-accent-hover">Back to sign in</Link>}>
      <Card className="p-6">
        {sent ? (
          <div className="space-y-4">
            <div className="flex gap-3 text-sm text-fg-2">
              <MailCheck className="mt-0.5 h-5 w-5 shrink-0 text-accent" />
              <p>{sent.message} The link expires in 30 minutes and works once.</p>
            </div>
            <DeliveryNotice note={sent.note} />
          </div>
        ) : (
          <form onSubmit={onSubmit} className="space-y-4" noValidate>
            {error && <Alert tone="danger">{error}</Alert>}
            <Field label="Email" error={errors.email?.message}>{(id) => <Input id={id} type="email" autoComplete="email" autoFocus {...register("email")} />}</Field>
            <Button type="submit" className="w-full" loading={isSubmitting}>Send reset link</Button>
          </form>
        )}
      </Card>
    </AuthLayout>
  );
}

const resetSchema = z.object({ password: z.string().min(1, "Choose a password"), confirm: z.string().min(1, "Repeat the password") })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "Passwords do not match" })
  .superRefine((v, ctx) => {
    const c = checkPassword(v.password);
    if (!c.ok) ctx.addIssue({ code: "custom", path: ["password"], message: c.problem ?? "Choose a stronger password" });
  });

export function ResetPassword() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const token = params.get("token") ?? "";
  const invite = params.get("invite") === "1";
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, control, formState: { errors, isSubmitting } } = useForm<z.infer<typeof resetSchema>>({ resolver: zodResolver(resetSchema) });
  const password = useWatch({ control, name: "password" });
  const onSubmit = handleSubmit(async ({ password: pw }) => {
    setError(null);
    try {
      const res = await api.resetPassword(token, pw);
      navigate(`/signin?portal=${res.portal}`, { replace: true, state: { notice: res.message } });
    } catch (e) {
      setError(errorMessage(e));
    }
  });
  return (
    <AuthLayout title={invite ? "Activate your administrator account" : "Choose a new password"}
      subtitle={invite ? "You have been invited to administer a college on AcademicAdvisor. Choose a password to activate your account."
        : "After the change, every device signed in to your account is signed out."}
      footer={invite ? <>Link expired? Ask the platform administrator to resend the invitation.</>
        : <Link to="/forgot-password" className="text-accent hover:text-accent-hover">Request a new link</Link>}>
      <Card className="p-6">
        {!token ? <Alert tone="danger">This page needs the link from the email.</Alert> : (
          <form onSubmit={onSubmit} className="space-y-4" noValidate>
            {error && <Alert tone="danger">{error}</Alert>}
            <Field label="New password" error={errors.password?.message}>{(id) => <PasswordInput id={id} autoComplete="new-password" autoFocus {...register("password")} />}</Field>
            {!errors.password && <PasswordStrength password={password ?? ""} />}
            <Field label="Confirm new password" error={errors.confirm?.message}>{(id) => <PasswordInput id={id} autoComplete="new-password" {...register("confirm")} />}</Field>
            <Button type="submit" className="w-full" loading={isSubmitting}>{invite ? "Activate account" : "Change password"}</Button>
          </form>
        )}
      </Card>
    </AuthLayout>
  );
}

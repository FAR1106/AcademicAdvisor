import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Alert, Button, Card, CardBody, CardHeader, Field, Input, PageHeader } from "@/components/ui";
import { useAuth } from "@/contexts/AuthContext";
import { checkPassword } from "@/lib/password";
import { errorMessage, formatDate } from "@/lib/utils";
import { api } from "@/services/api";

const nameSchema = z.object({ full_name: z.string().trim().min(2, "Enter your name") });
const passwordSchema = z.object({
  current_password: z.string().min(1, "Enter your current password"),
  new_password: z.string().min(1, "Choose a new password"),
  confirm: z.string(),
}).refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "Passwords do not match" })
  .superRefine((v, ctx) => {
    const c = checkPassword(v.new_password);
    if (!c.ok) ctx.addIssue({ code: "custom", path: ["new_password"], message: c.problem ?? "Choose a stronger password" });
  });

const ROLE_LABEL = { student: "Student", college_admin: "College administrator", super_admin: "Platform administrator" } as const;

export default function Profile() {
  const { user, refresh } = useAuth();
  const [nameMsg, setNameMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [pwMsg, setPwMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const nameForm = useForm<z.infer<typeof nameSchema>>({ resolver: zodResolver(nameSchema), defaultValues: { full_name: user?.full_name ?? "" } });
  const pwForm = useForm<z.infer<typeof passwordSchema>>({ resolver: zodResolver(passwordSchema) });
  if (!user) return null;

  const saveName = nameForm.handleSubmit(async (v) => {
    setNameMsg(null);
    try { await api.updateProfile({ full_name: v.full_name }); await refresh(); setNameMsg({ ok: true, text: "Name updated." }); }
    catch (e) { setNameMsg({ ok: false, text: errorMessage(e) }); }
  });
  const savePassword = pwForm.handleSubmit(async (v) => {
    setPwMsg(null);
    try { await api.updateProfile({ current_password: v.current_password, new_password: v.new_password }); pwForm.reset(); setPwMsg({ ok: true, text: "Password changed." }); }
    catch (e) { setPwMsg({ ok: false, text: errorMessage(e) }); }
  });

  return (
    <>
      <PageHeader title="Profile" description="Your account details and password." />
      <div className="grid max-w-4xl gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Account" />
          <CardBody className="space-y-4 pt-3">
            <dl className="space-y-2.5 text-sm">
              {[["Email", user.email], ["Role", ROLE_LABEL[user.role]], ["College", user.institution?.name ?? "Platform"],
                ...(user.student_number ? [["Student ID", user.student_number]] : []), ...(user.designation ? [["Designation", user.designation]] : []),
                ["Member since", formatDate(user.created_at, false)]].map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4"><dt className="text-muted">{k}</dt><dd className="truncate text-fg">{v}</dd></div>
              ))}
            </dl>
            <form onSubmit={saveName} className="space-y-3 border-t border-border/60 pt-4" noValidate>
              {nameMsg && <Alert tone={nameMsg.ok ? "success" : "danger"}>{nameMsg.text}</Alert>}
              <Field label="Full name" error={nameForm.formState.errors.full_name?.message}>
                {(id) => <Input id={id} autoComplete="name" {...nameForm.register("full_name")} />}
              </Field>
              <Button type="submit" variant="secondary" loading={nameForm.formState.isSubmitting}>Save name</Button>
            </form>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Change password" />
          <CardBody className="pt-3">
            {user.is_demo ? <Alert tone="info">Demo account passwords cannot be changed.</Alert> : (
            <form onSubmit={savePassword} className="space-y-3" noValidate>
              {pwMsg && <Alert tone={pwMsg.ok ? "success" : "danger"}>{pwMsg.text}</Alert>}
              <Field label="Current password" error={pwForm.formState.errors.current_password?.message}>
                {(id) => <Input id={id} type="password" autoComplete="current-password" {...pwForm.register("current_password")} />}
              </Field>
              <Field label="New password" error={pwForm.formState.errors.new_password?.message} hint="At least 8 characters, using three of: lowercase, uppercase, numbers, symbols.">
                {(id) => <Input id={id} type="password" autoComplete="new-password" {...pwForm.register("new_password")} />}
              </Field>
              <Field label="Confirm new password" error={pwForm.formState.errors.confirm?.message}>
                {(id) => <Input id={id} type="password" autoComplete="new-password" {...pwForm.register("confirm")} />}
              </Field>
              <Button type="submit" variant="secondary" loading={pwForm.formState.isSubmitting}>Change password</Button>
              <p className="text-[12px] text-muted">Other devices signed in to this account are signed out.</p>
            </form>
            )}
          </CardBody>
        </Card>
      </div>
    </>
  );
}

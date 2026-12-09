import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, Clock } from "lucide-react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";
import { AuthLayout, CodeVerification, PasswordInput, PasswordStrength } from "@/components/auth";
import { Alert, Badge, Button, Card, Field, Input, Select, Textarea } from "@/components/ui";
import { checkPassword, parseDomains } from "@/lib/password";
import { errorMessage } from "@/lib/utils";
import { api, INSTITUTION_TYPES, type InstitutionType } from "@/services/api";

const domainPattern = /^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$/;
const websitePattern = /^(https?:\/\/)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}(:\d+)?(\/.*)?$/i;

const schema = z.object({
  institution_name: z.string().trim().min(3, "Enter the official name"),
  institution_type: z.enum(INSTITUTION_TYPES, { message: "Choose the institution type" }),
  website: z.string().trim().regex(websitePattern, "Enter the official website, e.g. https://www.college.edu"),
  country: z.string().trim().min(2, "Enter the country"),
  address: z.string().trim().min(5, "Enter the institution's address"),
  domains: z.string().refine((v) => parseDomains(v).length > 0, "Enter at least one email domain")
    .refine((v) => parseDomains(v).every((d) => domainPattern.test(d)), "Use domains like college.edu, separated by commas"),
  admin_full_name: z.string().trim().min(2, "Enter the contact person's full name"),
  designation: z.string().trim().min(2, "Enter their role at the institution"),
  email: z.string().min(1, "Enter the official institutional email").email("Enter a valid email address"),
  phone: z.string().trim().max(40).optional(),
  verification_notes: z.string().trim().max(2000).optional(),
  password: z.string().min(1, "Choose a password"),
  confirm: z.string().min(1, "Repeat the password"),
}).refine((v) => v.password === v.confirm, { path: ["confirm"], message: "Passwords do not match" })
  .refine((v) => parseDomains(v.domains).includes(v.email.split("@")[1]?.toLowerCase() ?? ""), {
    path: ["email"], message: "Use an official email at one of the institution's domains" })
  .superRefine((v, ctx) => {
    const c = checkPassword(v.password, v.email, v.admin_full_name);
    if (!c.ok) ctx.addIssue({ code: "custom", path: ["password"], message: c.problem ?? "Choose a stronger password" });
  });
type Form = z.infer<typeof schema>;

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <fieldset className="space-y-4 border-t border-border/60 pt-5 first:border-0 first:pt-0">
      <legend className="mb-1 text-[12px] font-medium uppercase tracking-wider text-muted">{title}</legend>
      {hint && <p className="-mt-2 text-[12.5px] text-fg-2">{hint}</p>}
      {children}
    </fieldset>
  );
}

export default function CollegeAdminRegistration() {
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<{ email: string; note?: string } | null>(null);
  const [submitted, setSubmitted] = useState<{ name: string; message?: string } | null>(null);
  const { register, handleSubmit, control, formState: { errors, isSubmitting } } = useForm<Form>({ resolver: zodResolver(schema) });
  const [password, email, name, institutionName] = useWatch({ control, name: ["password", "email", "admin_full_name", "institution_name"] });

  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    try {
      const res = await api.registerCollegeAdmin({
        institution_name: v.institution_name, institution_type: v.institution_type as InstitutionType, website: v.website, country: v.country,
        address: v.address, allowed_email_domains: parseDomains(v.domains), admin_full_name: v.admin_full_name, designation: v.designation,
        email: v.email, phone: v.phone || undefined, password: v.password, verification_notes: v.verification_notes || undefined,
      });
      setPending({ email: res.email, note: res.delivery_note });
    } catch (e) {
      setError(errorMessage(e, "Could not submit the registration."));
    }
  });

  if (submitted) {
    return (
      <AuthLayout title="Registration submitted">
        <Card className="p-6">
          <div className="flex gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-warn/12 text-warn"><Clock className="h-5 w-5" /></span>
            <div className="text-sm leading-relaxed text-fg-2">
              <div className="flex flex-wrap items-center gap-2"><p className="font-medium text-fg">{submitted.name}</p><Badge tone="warn" dot>Pending Approval</Badge></div>
              <p className="mt-2">{submitted.message}</p>
              <p className="mt-2">Once approved, the institution is activated and you become its first College Administrator. You can then configure student email domains and upload academic datasets. Your college only registers once; further administrators and students join it later.</p>
              <Link to="/signin?portal=college_admin" className="mt-4 inline-block text-accent hover:text-accent-hover">Go to College Administrator sign-in</Link>
            </div>
          </div>
        </Card>
      </AuthLayout>
    );
  }

  if (pending) {
    return (
      <AuthLayout title="Verify the official email" subtitle="Confirm the contact email before the registration is sent for review.">
        <CodeVerification email={pending.email} deliveryNote={pending.note} purposeText="submit your college's registration for review"
          onVerify={async (code) => {
            const res = await api.verifyEmail(pending.email, code, "college_admin");
            setSubmitted({ name: institutionName, message: res.message });
          }}
          onResend={async () => (await api.resendVerification(pending.email, "college_admin")).delivery_note} />
      </AuthLayout>
    );
  }

  return (
    <AuthLayout wide title="Register Your College"
      subtitle="For an institution that wants to join AcademicAdvisor. The platform administrator reviews every registration before the college is activated."
      footer={<>Already approved? <Link to="/signin?portal=college_admin" className="text-accent hover:text-accent-hover">Sign in as a College Administrator</Link></>}>
      <Link to="/signup" className="-mt-3 mb-4 inline-flex items-center gap-1.5 text-[13px] text-fg-2 hover:text-fg"><ArrowLeft className="h-3.5 w-3.5" />Registration options</Link>
      <Card className="p-6">
        <form onSubmit={onSubmit} className="space-y-5" noValidate>
          {error && <Alert tone="danger">{error}</Alert>}
          <Section title="Institution">
            <div className="grid gap-4 sm:grid-cols-[1.6fr_1fr]">
              <Field label="Official college / university name" error={errors.institution_name?.message}>
                {(id) => <Input id={id} autoComplete="organization" {...register("institution_name")} />}
              </Field>
              <Field label="Institution type" error={errors.institution_type?.message}>
                {(id) => (
                  <Select id={id} defaultValue="" {...register("institution_type")}>
                    <option value="" disabled>Select</option>
                    {INSTITUTION_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                  </Select>
                )}
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Official website" error={errors.website?.message}>{(id) => <Input id={id} placeholder="https://www.college.edu" {...register("website")} />}</Field>
              <Field label="Country" error={errors.country?.message}>{(id) => <Input id={id} autoComplete="country-name" {...register("country")} />}</Field>
            </div>
            <Field label="Institutional address" error={errors.address?.message}>{(id) => <Input id={id} autoComplete="street-address" {...register("address")} />}</Field>
            <Field label="Permitted student email domains" error={errors.domains?.message} hint="Only addresses at these domains can register as your students. Separate several with commas.">
              {(id) => <Input id={id} placeholder="college.edu, students.college.edu" {...register("domains")} />}
            </Field>
          </Section>
          <Section title="Contact person" hint="This person becomes the college's first administrator after approval.">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Full name" error={errors.admin_full_name?.message}>{(id) => <Input id={id} autoComplete="name" {...register("admin_full_name")} />}</Field>
              <Field label="Designation" error={errors.designation?.message} hint="e.g. Registrar, Dean of Academics">{(id) => <Input id={id} autoComplete="organization-title" {...register("designation")} />}</Field>
              <Field label="Official institutional email" error={errors.email?.message}>{(id) => <Input id={id} type="email" autoComplete="email" {...register("email")} />}</Field>
              <Field label="Phone (optional)">{(id) => <Input id={id} type="tel" autoComplete="tel" {...register("phone")} />}</Field>
            </div>
            <Field label="Supporting information (optional)" hint="Anything that helps the reviewer confirm the institution and your role, such as a staff directory link or accreditation number.">
              {(id) => <Textarea id={id} rows={3} {...register("verification_notes")} />}
            </Field>
          </Section>
          <Section title="Administrator password" hint="Used to sign in once the college is approved.">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Password" error={errors.password?.message}>{(id) => <PasswordInput id={id} autoComplete="new-password" {...register("password")} />}</Field>
              <Field label="Confirm password" error={errors.confirm?.message}>{(id) => <PasswordInput id={id} autoComplete="new-password" {...register("confirm")} />}</Field>
            </div>
            {!errors.password && <PasswordStrength password={password ?? ""} email={email} name={name} />}
          </Section>
          <Button type="submit" className="w-full sm:w-auto" loading={isSubmitting}>Submit registration</Button>
        </form>
      </Card>
    </AuthLayout>
  );
}

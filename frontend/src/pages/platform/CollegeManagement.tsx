import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, Mail, Plus, Search, Send, Settings2 } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { ActivityList } from "@/components/ActivityList";
import { Alert, Badge, Button, Card, EmptyState, Field, Input, Modal, PageHeader, Select, Spinner, StatusBadge, Tabs,
  TableWrap, Td, Th } from "@/components/ui";
import { parseDomains } from "@/lib/password";
import { cn, errorMessage, formatDate, formatNumber } from "@/lib/utils";
import { ApplicationList } from "@/pages/platform/ApplicationList";
import { api, INSTITUTION_TYPES, type AdminAccount, type CollegeStatusRow, type PlatformInstitution } from "@/services/api";

type TabKey = "all" | "pending" | "approved" | "suspended" | "rejected";

function delivered(mode?: string) {
  return mode === "outbox" ? " (development mode: the email was written to data/outbox on the server)" : "";
}

/* ------------------------------------------------------------ add a college */

function AddCollegeModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (msg: string) => void }) {
  const queryClient = useQueryClient();
  const empty = { institution_name: "", institution_type: "University", website: "", country: "", address: "", domains: "", require_student_id: false,
    admin_full_name: "", admin_email: "", designation: "" };
  const [f, setF] = useState(empty);
  const create = useMutation({
    mutationFn: () => api.createInstitution({ ...f, allowed_email_domains: parseDomains(f.domains), website: f.website || undefined,
      country: f.country || undefined, address: f.address || undefined, designation: f.designation || undefined }),
    onSuccess: (r) => {
      void queryClient.invalidateQueries();
      onCreated(`${r.name} was added and is active. An invitation to set a password was sent to ${r.admin.email}${delivered(r.invitation_delivery)}.`);
      setF(empty);
      onClose();
    },
  });
  const set = (k: keyof typeof empty) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const submit = (e: FormEvent) => { e.preventDefault(); create.mutate(); };
  return (
    <Modal open={open} onClose={onClose} title="Add a college" wide
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="add-college" loading={create.isPending}>Add college and invite administrator</Button></>}>
      <form id="add-college" onSubmit={submit} className="space-y-4">
        <p className="text-[13px] leading-relaxed text-fg-2">The college is active immediately, without public registration. Its administrator receives an email invitation to choose their own password; you never set or see it.</p>
        {create.isError && <Alert tone="danger">{errorMessage(create.error)}</Alert>}
        <div className="grid gap-4 sm:grid-cols-[1.6fr_1fr]">
          <Field label="Official name">{(id) => <Input id={id} value={f.institution_name} onChange={set("institution_name")} required />}</Field>
          <Field label="Institution type">{(id) => <Select id={id} value={f.institution_type} onChange={set("institution_type")}>{INSTITUTION_TYPES.map((t) => <option key={t}>{t}</option>)}</Select>}</Field>
          <Field label="Website (optional)">{(id) => <Input id={id} value={f.website} onChange={set("website")} placeholder="https://" />}</Field>
          <Field label="Country (optional)">{(id) => <Input id={id} value={f.country} onChange={set("country")} />}</Field>
        </div>
        <Field label="Address (optional)">{(id) => <Input id={id} value={f.address} onChange={set("address")} />}</Field>
        <Field label="Permitted student email domains" hint="Comma separated, e.g. college.edu">{(id) => <Input id={id} value={f.domains} onChange={set("domains")} required />}</Field>
        <label className="flex items-center gap-2.5 text-sm text-fg-2">
          <input type="checkbox" checked={f.require_student_id} onChange={(e) => setF({ ...f, require_student_id: e.target.checked })} className="h-4 w-4 accent-[var(--color-accent)]" />
          Require a student ID at registration
        </label>
        <div className="border-t border-border/60 pt-4">
          <p className="mb-3 text-[12px] font-medium uppercase tracking-wider text-muted">Initial College Administrator</p>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Full name">{(id) => <Input id={id} value={f.admin_full_name} onChange={set("admin_full_name")} required />}</Field>
            <Field label="Official email">{(id) => <Input id={id} type="email" value={f.admin_email} onChange={set("admin_email")} required />}</Field>
            <Field label="Designation (optional)">{(id) => <Input id={id} value={f.designation} onChange={set("designation")} />}</Field>
          </div>
        </div>
      </form>
    </Modal>
  );
}

/* --------------------------------------------------------- manage a college */

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="border-t border-border/60 pt-5 first:border-0 first:pt-0">
      <div className="mb-3 flex items-center justify-between gap-3"><h3 className="text-sm font-semibold">{title}</h3>{action}</div>
      {children}
    </section>
  );
}

function StatusLine({ label, children }: { label: string; children: ReactNode }) {
  return <div className="flex items-center justify-between gap-4 py-1 text-sm"><span className="text-muted">{label}</span><span className="text-right text-fg">{children}</span></div>;
}

function ManageCollege({ id, onClose }: { id: number | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const detail = useQuery({ queryKey: ["institution", id], queryFn: () => api.institution(id!), enabled: id !== null });
  const [form, setForm] = useState({ name: "", institution_type: "", website: "", country: "", address: "", domains: "", require_student_id: false });
  const [invite, setInvite] = useState({ full_name: "", email: "", designation: "" });
  const [msg, setMsg] = useState<{ tone: "success" | "danger"; text: string } | null>(null);
  const d = detail.data;

  useEffect(() => {
    if (d) setForm({ name: d.name, institution_type: d.institution_type ?? "", website: d.website ?? "", country: d.country ?? "",
      address: d.address ?? "", domains: d.allowed_email_domains.join(", "), require_student_id: d.require_student_id });
  }, [d]);
  useEffect(() => setMsg(null), [id]);

  const refresh = () => { void queryClient.invalidateQueries(); };
  const fail = (e: unknown) => setMsg({ tone: "danger", text: errorMessage(e) });
  const save = useMutation({
    mutationFn: () => api.updatePlatformInstitution(id!, { name: form.name, institution_type: form.institution_type || undefined, website: form.website || undefined,
      country: form.country || undefined, address: form.address || undefined, allowed_email_domains: parseDomains(form.domains), require_student_id: form.require_student_id }),
    onSuccess: () => { setMsg({ tone: "success", text: "Configuration saved." }); refresh(); }, onError: fail,
  });
  const setStatus = useMutation({
    mutationFn: (action: "approve" | "suspend") => api.institutionDecision(id!, action),
    onSuccess: (_, a) => { setMsg({ tone: "success", text: a === "suspend" ? "College suspended. Its users can no longer sign in." : "College activated." }); refresh(); }, onError: fail,
  });
  const sendInvite = useMutation({
    mutationFn: () => api.inviteAdmin(id!, { ...invite, designation: invite.designation || undefined }),
    onSuccess: (r) => { setMsg({ tone: "success", text: `Invitation sent to ${r.email}${delivered(r.invitation_delivery)}.` }); setInvite({ full_name: "", email: "", designation: "" }); refresh(); },
    onError: fail,
  });
  const resend = useMutation({
    mutationFn: (a: AdminAccount) => api.resendInvitation(a.id),
    onSuccess: (r, a) => setMsg({ tone: "success", text: `Invitation resent to ${a.email}${delivered(r.invitation_delivery)}.` }), onError: fail,
  });
  const toggle = useMutation({
    mutationFn: (a: AdminAccount) => api.setAdminActive(a.id, !a.is_active), onSuccess: refresh, onError: fail,
  });
  const ov = d?.status_overview;

  return (
    <Modal open={id !== null} onClose={onClose} title={d ? d.name : "College"} wide
      footer={d && (d.status === "approved"
        ? <Button variant="danger" loading={setStatus.isPending} onClick={() => setStatus.mutate("suspend")}>Suspend college</Button>
        : <Button loading={setStatus.isPending} onClick={() => setStatus.mutate("approve")}>Activate college</Button>)}>
      {detail.isLoading ? <Spinner /> : detail.isError ? <Alert tone="danger">{errorMessage(detail.error)}</Alert> : d && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-2">
            <StatusBadge status={d.status} label={d.status === "approved" ? "Active" : undefined} />
            {d.is_demo && <Badge tone="info">demo college</Badge>}
            <span>Registered {formatDate(d.created_at, false)}</span>
            <span>Last activity {d.last_activity_at ? formatDate(d.last_activity_at) : "none"}</span>
            <span>{formatNumber(d.student_count)} students</span>
          </div>
          {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

          <Section title="Dataset and model status">
            {!ov ? <p className="text-sm text-muted">No status available.</p> : (
              <div className="grid gap-x-8 sm:grid-cols-2">
                <StatusLine label="Published dataset">{ov.dataset.published_version_number ? `v${ov.dataset.published_version_number}, ${formatNumber(ov.dataset.course_count)} courses` : "None"}</StatusLine>
                <StatusLine label="Latest upload">{ov.dataset.latest_version_number ? <span className="inline-flex items-center gap-2">v{ov.dataset.latest_version_number}<StatusBadge status={ov.dataset.latest_status} /></span> : "-"}</StatusLine>
                <StatusLine label="Retrieval index"><StatusBadge status={ov.index.status} /></StatusLine>
                <StatusLine label="LoRA adapter">{ov.adapter.version_number ? <span className="inline-flex items-center gap-2">v{ov.adapter.version_number}<StatusBadge status={ov.adapter.freshness ?? "unknown"} /></span> : "None"}</StatusLine>
              </div>
            )}
          </Section>

          <Section title="College administrators">
            <ul className="divide-y divide-border/50">
              {d.admins.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center gap-3 py-2.5">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-fg">{a.full_name}{a.designation && <span className="font-normal text-fg-2"> - {a.designation}</span>}</p>
                    <p className="text-[12.5px] text-muted">{a.email} - last sign-in {a.last_login_at ? formatDate(a.last_login_at) : "never"}</p>
                  </div>
                  <StatusBadge status={a.status === "invited" ? "pending" : a.status} label={a.status === "invited" ? "Invitation sent" : undefined} />
                  {a.status === "invited" && <Button size="sm" variant="ghost" loading={resend.isPending && resend.variables?.id === a.id} onClick={() => resend.mutate(a)}><Send className="h-3.5 w-3.5" />Resend</Button>}
                  <Button size="sm" variant="ghost" loading={toggle.isPending && toggle.variables?.id === a.id} onClick={() => toggle.mutate(a)}>{a.is_active ? "Deactivate" : "Reactivate"}</Button>
                </li>
              ))}
              {d.admins.length === 0 && <li className="py-2 text-sm text-warn">This college has no administrator. Invite one below.</li>}
            </ul>
            <form onSubmit={(e) => { e.preventDefault(); sendInvite.mutate(); }} className="mt-3 grid gap-2 rounded-control border border-border/60 bg-surface/50 p-3 sm:grid-cols-[1fr_1.2fr_1fr_auto] sm:items-end">
              <Field label="Name">{(fid) => <Input id={fid} value={invite.full_name} onChange={(e) => setInvite({ ...invite, full_name: e.target.value })} required />}</Field>
              <Field label="Official email">{(fid) => <Input id={fid} type="email" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} required />}</Field>
              <Field label="Designation">{(fid) => <Input id={fid} value={invite.designation} onChange={(e) => setInvite({ ...invite, designation: e.target.value })} />}</Field>
              <Button type="submit" variant="secondary" loading={sendInvite.isPending}><Mail className="h-4 w-4" />Invite</Button>
            </form>
          </Section>

          <Section title="Institution configuration" action={<Button size="sm" loading={save.isPending} onClick={() => save.mutate()}>Save</Button>}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Official name">{(fid) => <Input id={fid} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
              <Field label="Institution type">{(fid) => (
                <Select id={fid} value={form.institution_type} onChange={(e) => setForm({ ...form, institution_type: e.target.value })}>
                  <option value="">Not set</option>{INSTITUTION_TYPES.map((t) => <option key={t}>{t}</option>)}
                </Select>)}</Field>
              <Field label="Website">{(fid) => <Input id={fid} value={form.website} onChange={(e) => setForm({ ...form, website: e.target.value })} />}</Field>
              <Field label="Country">{(fid) => <Input id={fid} value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} />}</Field>
            </div>
            <Field label="Address" className="mt-4">{(fid) => <Input id={fid} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} />}</Field>
            <Field label="Permitted student email domains" className="mt-4" hint="Comma separated. A domain can belong to one college only.">{(fid) => <Input id={fid} value={form.domains} onChange={(e) => setForm({ ...form, domains: e.target.value })} />}</Field>
            <label className="mt-3 flex items-center gap-2.5 text-sm text-fg-2">
              <input type="checkbox" checked={form.require_student_id} onChange={(e) => setForm({ ...form, require_student_id: e.target.checked })} className="h-4 w-4 accent-[var(--color-accent)]" />
              Require a student ID at registration
            </label>
          </Section>

          {d.application && (
            <Section title="Original registration">
              <p className="text-sm text-fg-2">{d.application.admin_full_name} ({d.application.designation}, {d.application.admin_email}) applied on {formatDate(d.application.created_at, false)}; approved {formatDate(d.application.reviewed_at, false)}.</p>
              {d.application.verification_notes && <p className="mt-2 text-[13px] text-muted">{d.application.verification_notes}</p>}
            </Section>
          )}
          <Section title="Recent activity"><ActivityList entries={d.recent_activity.slice(0, 8)} /></Section>
        </div>
      )}
    </Modal>
  );
}

/* ---------------------------------------------------------------- page */

function CollegeTable({ rows, status, onManage }: { rows: PlatformInstitution[]; status: Map<number, CollegeStatusRow>; onManage: (id: number) => void }) {
  if (!rows.length) return <EmptyState icon={<Building2 className="h-5 w-5" />} title="No colleges here" />;
  return (
    <TableWrap>
      <thead><tr><Th>College</Th><Th>Status</Th><Th>Administrators</Th><Th>Students</Th><Th>Dataset / index</Th><Th>Adapter</Th><Th>Registered</Th><Th>Last activity</Th><Th /></tr></thead>
      <tbody>
        {rows.map((c) => {
          const s = status.get(c.id);
          const invited = c.admins.filter((a) => a.status === "invited").length;
          return (
            <tr key={c.id} className="transition-colors hover:bg-elevated/20">
              <Td>
                <button type="button" onClick={() => onManage(c.id)} className="text-left font-medium text-fg hover:text-accent">{c.name}</button>
                <p className="text-[12px] text-muted">{[c.institution_type, c.country].filter(Boolean).join(" - ") || c.allowed_email_domains.map((d) => "@" + d).join(", ")}</p>
              </Td>
              <Td><StatusBadge status={c.status} label={c.status === "approved" ? "Active" : undefined} />{c.is_demo && <Badge className="ml-1.5" tone="info">demo</Badge>}</Td>
              <Td className="text-[12.5px]">{c.admins.length ? <>{c.admins.length}{invited ? <span className="text-warn"> ({invited} invited)</span> : null}</> : <span className="text-warn">none</span>}</Td>
              <Td className="num">{formatNumber(c.student_count)}</Td>
              <Td>{c.published_version_number ? <span className="inline-flex items-center gap-2 text-[12.5px]">v{c.published_version_number} - {formatNumber(c.published_courses)}<StatusBadge status={s?.index.status ?? "unknown"} /></span> : <span className="text-muted">no dataset</span>}</Td>
              <Td>{s?.adapter.version_number ? <StatusBadge status={s.adapter.freshness ?? "unknown"} label={`v${s.adapter.version_number} ${s.adapter.freshness ?? ""}`} /> : <span className="text-muted">-</span>}</Td>
              <Td className="whitespace-nowrap">{formatDate(c.created_at, false)}</Td>
              <Td className="whitespace-nowrap">{c.last_activity_at ? formatDate(c.last_activity_at) : <span className="text-muted">-</span>}</Td>
              <Td className="text-right"><Button size="sm" variant="secondary" onClick={() => onManage(c.id)}><Settings2 className="h-3.5 w-3.5" />Manage</Button></Td>
            </tr>
          );
        })}
      </tbody>
    </TableWrap>
  );
}

export default function CollegeManagement() {
  const [params, setParams] = useSearchParams();
  const tab = (["all", "pending", "approved", "suspended", "rejected"].includes(params.get("tab") ?? "") ? params.get("tab") : "all") as TabKey;
  const [search, setSearch] = useState("");
  const [adding, setAdding] = useState(false);
  const [manage, setManage] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const colleges = useQuery({ queryKey: ["platform-institutions"], queryFn: api.platformInstitutions });
  const overview = useQuery({ queryKey: ["platform-overview"], queryFn: api.platformOverview });
  const apps = useQuery({ queryKey: ["registration-requests"], queryFn: () => api.registrationRequests() });
  const status = useMemo(() => new Map((overview.data?.colleges ?? []).map((r) => [r.institution.id, r])), [overview.data]);
  const list = colleges.data ?? [];
  const filtered = list.filter((c) => (tab === "all" || c.status === tab) && (!search || c.name.toLowerCase().includes(search.toLowerCase())));
  const appCount = (s: string) => apps.data?.items.filter((r) => r.status === s).length ?? 0;
  const setTab = (t: TabKey) => setParams(t === "all" ? {} : { tab: t }, { replace: true });

  return (
    <>
      <PageHeader title="College Management" description="Every participating college: applications, status, administrators, data and models."
        actions={<Button onClick={() => setAdding(true)}><Plus className="h-4 w-4" />Add college</Button>} />
      {notice && <Alert tone="success" className="mb-4">{notice}</Alert>}
      <Tabs value={tab} onChange={setTab} items={[
        { value: "all", label: "All colleges", count: list.length },
        { value: "pending", label: "Pending applications", count: appCount("pending") },
        { value: "approved", label: "Approved", count: list.filter((c) => c.status === "approved").length },
        { value: "suspended", label: "Suspended", count: list.filter((c) => c.status === "suspended").length },
        { value: "rejected", label: "Rejected applications", count: appCount("rejected") },
      ]} />
      <div className="mt-5">
        {tab === "pending" || tab === "rejected" ? <ApplicationList filter={tab} /> : (
          <>
            <div className="relative mb-4 max-w-sm">
              <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
              <Input aria-label="Search colleges" placeholder="Search colleges" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" />
            </div>
            <Card>
              {colleges.isLoading ? <Spinner /> : colleges.isError ? <div className="p-5"><Alert tone="danger">{errorMessage(colleges.error)}</Alert></div>
                : <CollegeTable rows={filtered} status={status} onManage={setManage} />}
            </Card>
            {tab === "all" && appCount("pending") > 0 && (
              <button type="button" onClick={() => setTab("pending")} className={cn("mt-4 text-sm text-warn hover:underline")}>
                {appCount("pending")} application{appCount("pending") === 1 ? "" : "s"} pending approval - review
              </button>
            )}
          </>
        )}
      </div>
      <AddCollegeModal open={adding} onClose={() => setAdding(false)} onCreated={setNotice} />
      <ManageCollege id={manage} onClose={() => setManage(null)} />
    </>
  );
}

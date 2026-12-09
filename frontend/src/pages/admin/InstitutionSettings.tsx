import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Alert, Button, Card, CardBody, CardHeader, Field, Input, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { useAuth } from "@/contexts/AuthContext";
import { errorMessage } from "@/lib/utils";
import { api } from "@/services/api";

const DOMAIN = /^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$/;

export default function InstitutionSettings() {
  const queryClient = useQueryClient();
  const { refresh } = useAuth();
  const q = useQuery({ queryKey: ["institution-settings"], queryFn: api.institutionSettings });
  const [name, setName] = useState("");
  const [requireId, setRequireId] = useState(false);
  const [domains, setDomains] = useState<string[]>([]);
  const [newDomain, setNewDomain] = useState("");
  const [domainError, setDomainError] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => { if (q.data) { setName(q.data.name); setDomains(q.data.allowed_email_domains); setRequireId(q.data.require_student_id); } }, [q.data]);
  if (q.isLoading) return <Spinner />;
  if (q.isError) return <Alert tone="danger">{errorMessage(q.error)}</Alert>;

  const addDomain = () => {
    const d = newDomain.trim().toLowerCase().replace(/^@/, "");
    if (!DOMAIN.test(d)) { setDomainError("Enter a domain like college.edu"); return; }
    if (!domains.includes(d)) setDomains([...domains, d]);
    setNewDomain(""); setDomainError(null);
  };
  const save = async () => {
    setMsg(null); setSaving(true);
    try {
      await api.updateInstitutionSettings({ name: name.trim(), allowed_email_domains: domains, require_student_id: requireId });
      await refresh();
      void queryClient.invalidateQueries();
      setMsg({ ok: true, text: "Settings saved." });
    } catch (e) { setMsg({ ok: false, text: errorMessage(e) }); } finally { setSaving(false); }
  };

  return (
    <>
      <PageHeader title="Institution settings" description="Your college's name and the email domains students may register with." />
      <div className="max-w-2xl space-y-5">
        {msg && <Alert tone={msg.ok ? "success" : "danger"}>{msg.text}</Alert>}
        <Card>
          <CardHeader title="General" action={<StatusBadge status={q.data!.status} />} />
          <CardBody className="pt-3">
            <Field label="Institution name">{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Allowed email domains" description="Only addresses at these domains can create student accounts. Administrator access is never granted by email domain." />
          <CardBody className="space-y-4 pt-3">
            <div className="flex flex-wrap gap-2">
              {domains.map((d) => (
                <span key={d} className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface py-1 pl-3 pr-1.5 text-[13px] text-fg">
                  @{d}
                  <button type="button" disabled={domains.length === 1} onClick={() => setDomains(domains.filter((x) => x !== d))}
                    className="rounded-full p-0.5 text-muted hover:text-danger disabled:opacity-30" aria-label={`Remove ${d}`}><X className="h-3.5 w-3.5" /></button>
                </span>
              ))}
            </div>
            <div className="flex gap-2">
              <Input aria-label="New domain" placeholder="students.college.edu" value={newDomain} onChange={(e) => setNewDomain(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addDomain(); } }} />
              <Button variant="secondary" onClick={addDomain}><Plus className="h-4 w-4" />Add</Button>
            </div>
            {domainError && <p className="text-[12.5px] text-danger">{domainError}</p>}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Student registration" />
          <CardBody className="pt-3">
            <label className="flex cursor-pointer items-start gap-3">
              <input type="checkbox" checked={requireId} onChange={(e) => setRequireId(e.target.checked)} className="mt-1 h-4 w-4 accent-[var(--color-accent)]" />
              <span><span className="block text-sm font-medium text-fg">Require a student ID or registration number</span>
                <span className="text-[13px] text-fg-2">Students must enter it when they register. Each ID can be used by one account.</span></span>
            </label>
          </CardBody>
        </Card>
        <div className="flex justify-end"><Button loading={saving} disabled={!name.trim() || !domains.length} onClick={save}>Save settings</Button></div>
      </div>
    </>
  );
}

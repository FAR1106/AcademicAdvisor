import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ClipboardCheck, Globe, Mail, MapPin, X } from "lucide-react";
import { useState } from "react";
import { Alert, Badge, Button, Card, CardBody, EmptyState, Field, Modal, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { errorMessage, formatDate } from "@/lib/utils";
import { api, type RegistrationRequest } from "@/services/api";

type Filter = "pending" | "approved" | "rejected";

/** College registration applications with a given status; pending ones can be approved or rejected. */
export function ApplicationList({ filter }: { filter: Filter }) {
  const queryClient = useQueryClient();
  const [rejecting, setRejecting] = useState<RegistrationRequest | null>(null);
  const [reason, setReason] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const all = useQuery({ queryKey: ["registration-requests"], queryFn: () => api.registrationRequests() });
  const decide = useMutation({
    mutationFn: ({ r, action }: { r: RegistrationRequest; action: "approve" | "reject" }) => api.decideRequest(r.id, action, action === "reject" ? reason || undefined : undefined),
    onSuccess: (_, { r, action }) => {
      setRejecting(null); setReason("");
      setNotice(action === "approve" ? `${r.institution_name} is now active. ${r.admin_full_name} can sign in as its College Admin.` : `The application from ${r.institution_name} was rejected.`);
      void queryClient.invalidateQueries();
    },
  });
  const rows = all.data?.items.filter((r) => r.status === filter) ?? [];

  return (
    <>
      {all.data?.restricted && <Alert tone="info" className="mb-4">{all.data.message}</Alert>}
      {notice && <Alert tone="success" className="mb-4">{notice}</Alert>}
      {decide.isError && <Alert tone="danger" className="mb-4">{errorMessage(decide.error)}</Alert>}
      <div className="space-y-4">
        {all.isLoading ? <Spinner /> : all.isError ? <Alert tone="danger">{errorMessage(all.error)}</Alert> : rows.length === 0 ? (
          <Card><EmptyState icon={<ClipboardCheck className="h-5 w-5" />} title={filter === "pending" ? "No applications waiting" : `No ${filter} applications`}
            description={filter === "pending" ? "New applications appear here once the applicant has verified their email." : undefined} /></Card>
        ) : rows.map((r) => (
          <Card key={r.id} className="animate-fade-in">
            <CardBody>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold">{r.institution_name}</h2>
                  <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-fg-2">
                    {r.institution_type && <span>{r.institution_type}</span>}
                    {(r.address || r.city || r.country) && <span className="flex items-center gap-1.5"><MapPin className="h-3.5 w-3.5" />{[r.address ?? r.city, r.country].filter(Boolean).join(", ")}</span>}
                    {r.website && <span className="flex items-center gap-1.5"><Globe className="h-3.5 w-3.5" />{r.website}</span>}
                    <span>Applied {formatDate(r.created_at)}</span>
                  </div>
                </div>
                <StatusBadge status={r.status} label={r.status === "pending" ? "Pending approval" : undefined} />
              </div>
              <dl className="mt-4 grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2">
                <div><dt className="text-[12px] uppercase tracking-wider text-muted">Administrator</dt><dd className="mt-0.5 text-fg">{r.admin_full_name} - {r.designation}</dd></div>
                <div><dt className="text-[12px] uppercase tracking-wider text-muted">Official email</dt>
                  <dd className="mt-0.5 flex items-center gap-2 text-fg"><Mail className="h-3.5 w-3.5 text-muted" />{r.admin_email}{r.email_verified && <Badge tone="success">verified</Badge>}</dd></div>
                <div><dt className="text-[12px] uppercase tracking-wider text-muted">Student email domains</dt><dd className="mt-0.5 text-fg">{r.allowed_email_domains.map((d) => "@" + d).join(", ")}</dd></div>
                {r.phone && <div><dt className="text-[12px] uppercase tracking-wider text-muted">Phone</dt><dd className="mt-0.5 text-fg">{r.phone}</dd></div>}
              </dl>
              {r.verification_notes && <p className="mt-4 rounded-control border border-border/60 bg-surface/60 p-3 text-[13.5px] leading-relaxed text-fg-2">{r.verification_notes}</p>}
              {r.review_reason && <p className="mt-3 text-[13px] text-fg-2">Reason: {r.review_reason}</p>}
              {r.status === "pending" && !all.data?.restricted && (
                <div className="mt-5 flex flex-wrap gap-2">
                  <Button loading={decide.isPending && decide.variables?.r.id === r.id && decide.variables.action === "approve"} onClick={() => decide.mutate({ r, action: "approve" })}>
                    <Check className="h-4 w-4" />Approve and activate
                  </Button>
                  <Button variant="danger" onClick={() => { decide.reset(); setRejecting(r); }}><X className="h-4 w-4" />Reject</Button>
                </div>
              )}
            </CardBody>
          </Card>
        ))}
      </div>
      <Modal open={Boolean(rejecting)} onClose={() => setRejecting(null)} title={`Reject ${rejecting?.institution_name ?? ""}?`}
        footer={<><Button variant="secondary" onClick={() => setRejecting(null)}>Cancel</Button>
          <Button variant="danger" loading={decide.isPending} onClick={() => rejecting && decide.mutate({ r: rejecting, action: "reject" })}>Reject application</Button></>}>
        <Field label="Reason (optional, kept with the application)">{(id) => <Textarea id={id} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </Modal>
    </>
  );
}

/** Count of applications waiting for review (shared query with the list). */
export function usePendingApplications() {
  return useQuery({ queryKey: ["registration-requests"], queryFn: () => api.registrationRequests(), refetchInterval: 60_000 });
}

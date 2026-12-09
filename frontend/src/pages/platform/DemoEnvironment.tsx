import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RotateCcw } from "lucide-react";
import { useState } from "react";
import { Alert, Button, Card, CardBody, CardHeader, Modal, PageHeader, Spinner, StatusBadge, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage } from "@/lib/utils";
import { api } from "@/services/api";

const ROLE_LABEL: Record<string, string> = { student: "Demo Student", college_admin: "Demo College Admin", super_admin: "Demo Super Admin" };

export default function DemoEnvironment() {
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const demo = useQuery({ queryKey: ["demo-environment"], queryFn: api.demoEnvironment });
  const reset = useMutation({
    mutationFn: api.resetDemo,
    onSuccess: (r) => {
      setConfirm(false);
      setDone(`Demo data reset: ${r.removed.chat_sessions} conversations, ${r.removed.users} extra accounts and ${r.removed.dataset_versions} extra dataset versions removed.`);
      void queryClient.invalidateQueries();
    },
  });
  if (demo.isLoading) return <Spinner />;
  if (demo.isError) return <Alert tone="danger">{errorMessage(demo.error)}</Alert>;
  const d = demo.data!;
  const ready = d.colleges.some((c) => c.baseline);

  return (
    <>
      <PageHeader title="Demo environment" description="Accounts behind the Quick Demo Access buttons. Demo accounts can only change the demo college."
        actions={<Button variant="secondary" disabled={!ready} onClick={() => { reset.reset(); setConfirm(true); }}><RotateCcw className="h-4 w-4" />Reset demo data</Button>} />
      {!d.enabled && <Alert tone="warn" className="mb-4" title="Quick Demo Access is turned off">Set DEMO_ACCESS_ENABLED=true in .env and restart the backend to show the demo buttons.</Alert>}
      {!ready && <Alert tone="warn" className="mb-4" title="No demo baseline">Run python scripts/manage.py setup-demo on the server to set up the demo college and accounts.</Alert>}
      {done && <Alert tone="success" className="mb-4">{done}</Alert>}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Demo colleges" />
          <CardBody className="px-0 pb-2 pt-3">
            <TableWrap>
              <thead><tr><Th>College</Th><Th>Status</Th><Th>Reset baseline</Th></tr></thead>
              <tbody>{d.colleges.map((c) => (
                <tr key={c.id}><Td className="font-medium text-fg">{c.name}</Td><Td><StatusBadge status={c.status} /></Td><Td>{c.baseline ? "Recorded" : <span className="text-warn">Missing</span>}</Td></tr>
              ))}</tbody>
            </TableWrap>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Demo accounts" description="Reached only through Quick Demo Access; no passwords are shown or needed." />
          <CardBody className="px-0 pb-2 pt-3">
            <TableWrap>
              <thead><tr><Th>Role</Th><Th>Account</Th><Th>College</Th></tr></thead>
              <tbody>{d.accounts.map((a) => (
                <tr key={a.email}><Td className="font-medium text-fg">{ROLE_LABEL[a.role] ?? a.role}</Td><Td>{a.email}</Td><Td>{a.institution ?? "Platform"}</Td></tr>
              ))}</tbody>
            </TableWrap>
          </CardBody>
        </Card>
      </div>
      <Modal open={confirm} onClose={() => setConfirm(false)} title="Reset demo data?"
        footer={<><Button variant="secondary" onClick={() => setConfirm(false)}>Cancel</Button><Button loading={reset.isPending} onClick={() => reset.mutate()}>Reset</Button></>}>
        <p className="text-sm leading-relaxed text-fg-2">Demo conversations, accounts registered in the demo college after setup, and dataset versions uploaded after setup are deleted. The demo college returns to its recorded catalog version and settings. Real colleges are not affected.</p>
        {reset.isError && <Alert tone="danger" className="mt-3">{errorMessage(reset.error)}</Alert>}
      </Modal>
    </>
  );
}

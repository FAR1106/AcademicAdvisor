import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Users } from "lucide-react";
import { Alert, Badge, Button, Card, EmptyState, PageHeader, Spinner, StatusBadge, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage, formatDate } from "@/lib/utils";
import { api } from "@/services/api";

export default function CollegeAdmins() {
  const queryClient = useQueryClient();
  const admins = useQuery({ queryKey: ["college-admins"], queryFn: api.collegeAdmins });
  const toggle = useMutation({
    mutationFn: ({ id, active }: { id: number; active: boolean }) => api.setAdminActive(id, active),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["college-admins"] }),
  });
  return (
    <>
      <PageHeader title="College admins" description="Administrators of every college. Deactivating one signs them out immediately." />
      {toggle.isError && <Alert tone="danger" className="mb-4">{errorMessage(toggle.error)}</Alert>}
      <Card>
        {admins.isLoading ? <Spinner /> : admins.isError ? <div className="p-5"><Alert tone="danger">{errorMessage(admins.error)}</Alert></div>
          : admins.data!.length === 0 ? <EmptyState icon={<Users className="h-5 w-5" />} title="No college admins yet" description="Approving a college application creates its first administrator." /> : (
            <TableWrap>
              <thead><tr><Th>Name</Th><Th>College</Th><Th>Designation</Th><Th>Email</Th><Th>Last sign-in</Th><Th>Status</Th><Th className="text-right">Action</Th></tr></thead>
              <tbody>
                {admins.data!.map((a) => (
                  <tr key={a.id}>
                    <Td className="font-medium text-fg">{a.full_name}{a.is_demo && <Badge className="ml-2" tone="info">demo</Badge>}</Td>
                    <Td>{a.institution.name}</Td>
                    <Td>{a.designation ?? <span className="text-muted">-</span>}</Td>
                    <Td>{a.email}</Td>
                    <Td className="whitespace-nowrap">{a.last_login_at ? formatDate(a.last_login_at) : <span className="text-muted">Never</span>}</Td>
                    <Td><StatusBadge status={a.is_active ? "active" : "inactive"} /></Td>
                    <Td className="text-right">
                      <Button size="sm" variant={a.is_active ? "ghost" : "outline"} loading={toggle.isPending && toggle.variables?.id === a.id}
                        onClick={() => toggle.mutate({ id: a.id, active: !a.is_active })}>{a.is_active ? "Deactivate" : "Reactivate"}</Button>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          )}
      </Card>
    </>
  );
}

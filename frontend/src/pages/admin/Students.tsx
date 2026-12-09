import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Users } from "lucide-react";
import { useEffect, useState } from "react";
import { Alert, Button, Card, EmptyState, Input, PageHeader, Spinner, StatusBadge, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage, formatDate } from "@/lib/utils";
import { api } from "@/services/api";

export default function Students() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => { const t = setTimeout(() => setDebounced(search), 250); return () => clearTimeout(t); }, [search]);
  const students = useQuery({ queryKey: ["students", debounced], queryFn: () => api.students(debounced || undefined) });
  const toggle = useMutation({
    mutationFn: ({ id, active }: { id: number; active: boolean }) => api.setStudentActive(id, active),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["students"] }),
  });

  return (
    <>
      <PageHeader title="Students" description="Students register themselves with an allowed email domain. Deactivated students cannot sign in." />
      <div className="relative mb-4 max-w-md">
        <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
        <Input aria-label="Search students" placeholder="Search by name or email" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" />
      </div>
      {toggle.isError && <Alert tone="danger" className="mb-4">{errorMessage(toggle.error)}</Alert>}
      <Card>
        {students.isLoading ? <Spinner /> : students.isError ? <div className="p-5"><Alert tone="danger">{errorMessage(students.error)}</Alert></div>
          : students.data!.length === 0 ? (
            <EmptyState icon={<Users className="h-5 w-5" />} title={debounced ? "No student matches" : "No students yet"}
              description={debounced ? undefined : "Students appear here after they register with your college email domain."} />
          ) : (
            <TableWrap>
              <thead><tr><Th>Name</Th><Th>Email</Th><Th>Registered</Th><Th>Last sign-in</Th><Th>Status</Th><Th className="text-right">Action</Th></tr></thead>
              <tbody>
                {students.data!.map((s) => (
                  <tr key={s.id}>
                    <Td className="font-medium text-fg">{s.full_name}</Td>
                    <Td>{s.email}</Td>
                    <Td className="whitespace-nowrap">{formatDate(s.created_at, false)}</Td>
                    <Td className="whitespace-nowrap">{s.last_login_at ? formatDate(s.last_login_at) : <span className="text-muted">Never</span>}</Td>
                    <Td><StatusBadge status={s.is_active ? "active" : "inactive"} /></Td>
                    <Td className="text-right">
                      <Button size="sm" variant={s.is_active ? "ghost" : "outline"} loading={toggle.isPending && toggle.variables?.id === s.id}
                        onClick={() => toggle.mutate({ id: s.id, active: !s.is_active })}>{s.is_active ? "Deactivate" : "Reactivate"}</Button>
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

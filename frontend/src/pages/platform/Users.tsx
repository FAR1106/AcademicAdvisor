import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Alert, Badge, Button, Card, Input, PageHeader, Select, Spinner, Stat, StatusBadge, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage, formatDate, formatNumber } from "@/lib/utils";
import { api } from "@/services/api";

const ROLE_LABEL: Record<string, string> = { student: "Student", college_admin: "College admin", super_admin: "Super admin" };

export default function Users() {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [role, setRole] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => { const t = setTimeout(() => { setDebounced(search); setPage(1); }, 250); return () => clearTimeout(t); }, [search]);
  const users = useQuery({ queryKey: ["platform-users", debounced, role, page], placeholderData: keepPreviousData,
    queryFn: () => api.platformUsers({ search: debounced || undefined, role: role || undefined, page }) });
  const d = users.data;
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;

  return (
    <>
      <PageHeader title="Users" description="Every account on the platform. Students and administrators are managed by their own college." />
      {d && (
        <div className="mb-5 grid gap-4 sm:grid-cols-3">
          {["student", "college_admin", "super_admin"].map((r) => <Stat key={r} label={`${ROLE_LABEL[r]}s`} value={formatNumber(d.counts_by_role[r] ?? 0)} />)}
        </div>
      )}
      <div className="mb-4 flex flex-wrap gap-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
          <Input aria-label="Search users" placeholder="Search by name or email" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" />
        </div>
        <Select aria-label="Role" value={role} onChange={(e) => { setRole(e.target.value); setPage(1); }} className="w-auto min-w-[180px]">
          <option value="">All roles</option>
          {Object.entries(ROLE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Select>
      </div>
      <Card>
        {users.isLoading ? <Spinner /> : users.isError ? <div className="p-5"><Alert tone="danger">{errorMessage(users.error)}</Alert></div> : (
          <>
            <TableWrap>
              <thead><tr><Th>Name</Th><Th>Email</Th><Th>Role</Th><Th>College</Th><Th>Email verified</Th><Th>Last sign-in</Th><Th>Status</Th></tr></thead>
              <tbody>
                {d!.items.map((u) => (
                  <tr key={u.id}>
                    <Td className="font-medium text-fg">{u.full_name}{u.is_demo && <Badge className="ml-2" tone="info">demo</Badge>}</Td>
                    <Td>{u.email}</Td>
                    <Td>{ROLE_LABEL[u.role] ?? u.role}</Td>
                    <Td>{u.institution ?? <span className="text-muted">Platform</span>}</Td>
                    <Td>{u.email_verified ? "Yes" : <span className="text-warn">Pending</span>}</Td>
                    <Td className="whitespace-nowrap">{u.last_login_at ? formatDate(u.last_login_at) : <span className="text-muted">Never</span>}</Td>
                    <Td><StatusBadge status={u.is_active ? "active" : "inactive"} /></Td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <div className="flex items-center justify-between gap-3 px-4 py-3 text-[13px] text-fg-2">
              <span className="num">{formatNumber(d!.total)} users</span>
              <div className="flex items-center gap-2">
                <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} aria-label="Previous page"><ChevronLeft className="h-4 w-4" /></Button>
                <span className="num">Page {page} of {pages}</span>
                <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => setPage((p) => p + 1)} aria-label="Next page"><ChevronRight className="h-4 w-4" /></Button>
              </div>
            </div>
          </>
        )}
      </Card>
    </>
  );
}

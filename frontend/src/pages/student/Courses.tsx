import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BookOpen, ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, EmptyState, Input, PageHeader, Select, Spinner, TableWrap, Td, Th } from "@/components/ui";
import { errorMessage, formatNumber } from "@/lib/utils";
import { api } from "@/services/api";

const PAGE_SIZE = 25;

export default function Courses({ basePath }: { basePath: string }) {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [department, setDepartment] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    const t = setTimeout(() => { setDebounced(search); setPage(1); }, 250);
    return () => clearTimeout(t);
  }, [search]);

  const departments = useQuery({ queryKey: ["departments"], queryFn: api.departments, retry: false });
  const courses = useQuery({
    queryKey: ["courses", debounced, department, page],
    queryFn: () => api.courses({ search: debounced || undefined, department: department || undefined, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData, retry: false,
  });
  const pages = courses.data ? Math.max(1, Math.ceil(courses.data.total / PAGE_SIZE)) : 1;

  return (
    <>
      <PageHeader title="Course explorer" description="Every course in your college's active catalog. Select a course to see its prerequisites and details." />
      <div className="mb-4 flex flex-wrap gap-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
          <Input aria-label="Search courses" placeholder="Search by code or title" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" />
        </div>
        {departments.data && departments.data.length > 0 && (
          <Select aria-label="Department" value={department} onChange={(e) => { setDepartment(e.target.value); setPage(1); }} className="w-auto min-w-[200px]">
            <option value="">All departments</option>
            {departments.data.map((d) => <option key={d} value={d}>{d}</option>)}
          </Select>
        )}
      </div>

      <Card>
        {courses.isLoading ? <Spinner /> : courses.isError ? (
          <div className="p-5"><Alert tone={/not published/i.test(errorMessage(courses.error)) ? "warn" : "danger"}>{errorMessage(courses.error)}</Alert></div>
        ) : courses.data!.items.length === 0 ? (
          <EmptyState icon={<BookOpen className="h-5 w-5" />} title="No courses match" description="Try a different code or fewer words." />
        ) : (
          <>
            <TableWrap>
              <thead><tr><Th>Code</Th><Th>Title</Th><Th>Credits</Th><Th>Department</Th><Th className="text-right">Prerequisites</Th></tr></thead>
              <tbody>
                {courses.data!.items.map((c) => (
                  <tr key={c.course_code} className="transition-colors hover:bg-elevated/25">
                    <Td className="whitespace-nowrap">
                      <Link to={`${basePath}/prerequisites/${encodeURIComponent(c.course_code)}`} className="font-medium text-fg hover:text-accent">{c.course_code}</Link>
                    </Td>
                    <Td className="max-w-[420px] text-fg">{c.course_title ?? <span className="text-muted">Not provided</span>}</Td>
                    <Td className="whitespace-nowrap">{c.credits ?? <span className="text-muted">-</span>}</Td>
                    <Td>{c.department ?? <span className="text-muted">-</span>}</Td>
                    <Td className="num text-right">{c.prerequisite_count || <span className="text-muted">none listed</span>}</Td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-[13px] text-fg-2">
              <span className="num">{formatNumber(courses.data!.total)} {courses.data!.total === 1 ? "course" : "courses"}</span>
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

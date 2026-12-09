import {
  BookOpen, Building2, ChevronsLeft, ChevronsRight, Cpu, Database, FlaskConical, GitBranch, History,
  LayoutDashboard, LogOut, Menu, MessageSquare, Presentation, ScrollText, Settings, ShieldCheck, UserCog, UserRound, Users, X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/utils";
import type { Role } from "@/types";

interface NavItem { to: string; label: string; icon: ReactNode; end?: boolean }
interface NavGroup { heading: string; items: NavItem[] }

const icon = "h-[18px] w-[18px] shrink-0";

const NAV: Record<Role, NavGroup[]> = {
  student: [
    { heading: "Advising", items: [
      { to: "/app", label: "Dashboard", icon: <LayoutDashboard className={icon} />, end: true },
      { to: "/app/chat", label: "Advising chat", icon: <MessageSquare className={icon} /> },
      { to: "/app/history", label: "Conversations", icon: <History className={icon} /> },
    ] },
    { heading: "Catalog", items: [
      { to: "/app/courses", label: "Course explorer", icon: <BookOpen className={icon} /> },
      { to: "/app/prerequisites", label: "Prerequisites", icon: <GitBranch className={icon} /> },
    ] },
    { heading: "Account", items: [{ to: "/app/profile", label: "Profile", icon: <UserRound className={icon} /> }] },
  ],
  college_admin: [
    { heading: "Administration", items: [
      { to: "/admin", label: "Dashboard", icon: <LayoutDashboard className={icon} />, end: true },
      { to: "/admin/datasets", label: "Datasets", icon: <Database className={icon} /> },
      { to: "/admin/students", label: "Students", icon: <Users className={icon} /> },
      { to: "/admin/models", label: "Models", icon: <Cpu className={icon} /> },
      { to: "/admin/settings", label: "Institution", icon: <Settings className={icon} /> },
    ] },
    { heading: "Research", items: [
      { to: "/admin/evaluation", label: "Evaluation", icon: <FlaskConical className={icon} /> },
      { to: "/admin/chat", label: "Advising chat", icon: <MessageSquare className={icon} /> },
      { to: "/admin/courses", label: "Course explorer", icon: <BookOpen className={icon} /> },
    ] },
    { heading: "Account", items: [{ to: "/admin/profile", label: "Profile", icon: <UserRound className={icon} /> }] },
  ],
  super_admin: [
    { heading: "Platform", items: [
      { to: "/platform", label: "Dashboard", icon: <LayoutDashboard className={icon} />, end: true },
      { to: "/platform/colleges", label: "College management", icon: <Building2 className={icon} /> },
      { to: "/platform/admins", label: "College admins", icon: <UserCog className={icon} /> },
      { to: "/platform/users", label: "Users", icon: <Users className={icon} /> },
    ] },
    { heading: "Operations", items: [
      { to: "/platform/activity", label: "Activity log", icon: <ScrollText className={icon} /> },
      { to: "/platform/demo", label: "Demo environment", icon: <Presentation className={icon} /> },
    ] },
    { heading: "Account", items: [{ to: "/platform/profile", label: "Profile", icon: <UserRound className={icon} /> }] },
  ],
};

const ROLE_LABEL: Record<Role, string> = { student: "Student", college_admin: "College admin", super_admin: "Platform admin" };
const COLLAPSE_KEY = "academicadvisor.sidebar";

export function AppShell() {
  const { user, signOut } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const doSignOut = async () => { await signOut(); navigate("/signin", { replace: true }); };
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === "1");
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => setMobileOpen(false), [location.pathname]);
  useEffect(() => localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0"), [collapsed]);
  if (!user) return null;
  const groups = NAV[user.role];
  const fullBleed = /\/chat(\/|$)/.test(location.pathname);

  const nav = (compact: boolean) => (
    <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4" aria-label="Main">
      {groups.map((group) => (
        <div key={group.heading}>
          {!compact && <p className="mb-1.5 px-2.5 text-[11px] font-medium uppercase tracking-[0.08em] text-muted">{group.heading}</p>}
          <ul className="space-y-0.5">
            {group.items.map((item) => (
              <li key={item.to}>
                <NavLink to={item.to} end={item.end} title={compact ? item.label : undefined}
                  className={({ isActive }) => cn(
                    "group relative flex h-9 items-center gap-3 rounded-control px-2.5 text-sm transition-colors",
                    compact && "justify-center px-0",
                    isActive ? "bg-accent/10 font-medium text-accent" : "text-fg-2 hover:bg-elevated/50 hover:text-fg")}>
                  {({ isActive }) => (
                    <>
                      {isActive && <span className="absolute left-0 top-2 h-5 w-0.5 rounded-full bg-accent" aria-hidden />}
                      {item.icon}
                      {!compact && <span className="truncate">{item.label}</span>}
                    </>
                  )}
                </NavLink>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );

  return (
    <div className="flex h-dvh flex-col">
      <header className="glass z-30 flex h-14 shrink-0 items-center gap-3 border-b border-border/70 px-3 sm:px-5">
        <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open navigation"><Menu className="h-5 w-5" /></Button>
        <Link to="/" className="flex items-center gap-2.5" aria-label="AcademicAdvisor home"><Logo /></Link>
        {user.institution && (
          <div className="ml-2 hidden min-w-0 items-center gap-2 border-l border-border pl-4 sm:flex">
            <Building2 className="h-4 w-4 shrink-0 text-muted" aria-hidden />
            <span className="truncate text-[13.5px] text-fg-2">{user.institution.name}</span>
          </div>
        )}
        <div className="ml-auto flex items-center gap-3">
          <div className="hidden text-right leading-tight sm:block">
            <p className="max-w-[180px] truncate text-[13.5px] font-medium text-fg">{user.full_name}</p>
            <p className="text-[12px] text-muted">{ROLE_LABEL[user.role]}</p>
          </div>
          <div className="flex h-8 w-8 items-center justify-center rounded-full border border-border bg-elevated/60 text-[12.5px] font-semibold text-fg" aria-hidden>
            {user.full_name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase()}
          </div>
          <Button variant="ghost" size="icon" onClick={doSignOut} aria-label="Sign out" title="Sign out"><LogOut className="h-[18px] w-[18px]" /></Button>
        </div>
      </header>

      {user.is_demo && (
        <div className="flex shrink-0 items-center justify-center gap-2 border-b border-accent/25 bg-accent/[0.07] px-4 py-1.5 text-center text-[12.5px] text-fg-2" role="status">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
          <span><span className="font-medium text-accent">Demo session</span> - {user.role === "super_admin"
            ? "you can view and manage the demo college only; real colleges and applications are hidden."
            : "you are using a demonstration college with public catalog data. Changes affect the demo college only."}</span>
        </div>
      )}
      <div className="flex min-h-0 flex-1">
        <aside className={cn("hidden shrink-0 flex-col border-r border-border/70 bg-surface/50 transition-[width] duration-200 lg:flex", collapsed ? "w-[60px]" : "w-60")}>
          {nav(collapsed)}
          <div className="border-t border-border/60 p-2">
            <Button variant="ghost" size="sm" className={cn("w-full", collapsed ? "px-0" : "justify-start")} onClick={() => setCollapsed((c) => !c)}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
              {collapsed ? <ChevronsRight className="h-4 w-4" /> : <><ChevronsLeft className="h-4 w-4" />Collapse</>}
            </Button>
          </div>
        </aside>

        {mobileOpen && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <div className="absolute inset-0 bg-black/60" onClick={() => setMobileOpen(false)} aria-hidden />
            <aside className="absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col border-r border-border bg-surface animate-fade-in">
              <div className="flex h-14 items-center justify-between border-b border-border/70 px-4">
                <Logo />
                <Button variant="ghost" size="icon" onClick={() => setMobileOpen(false)} aria-label="Close navigation"><X className="h-5 w-5" /></Button>
              </div>
              {user.institution && <p className="border-b border-border/60 px-5 py-3 text-[13px] text-fg-2">{user.institution.name}</p>}
              {nav(false)}
            </aside>
          </div>
        )}

        <main className={cn("page-glow min-w-0 flex-1", fullBleed ? "overflow-hidden" : "overflow-y-auto")}>
          {fullBleed ? <Outlet /> : (
            <div className="mx-auto w-full max-w-[1240px] px-4 py-7 sm:px-7 lg:px-9 animate-fade-in" key={location.pathname}><Outlet /></div>
          )}
        </main>
      </div>
    </div>
  );
}

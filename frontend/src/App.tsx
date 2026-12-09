import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Spinner } from "@/components/ui";
import { homeFor, useAuth } from "@/contexts/AuthContext";
import { AppShell } from "@/layouts/AppShell";
import { PublicLayout } from "@/layouts/PublicLayout";
import AdminDashboard from "@/pages/admin/AdminDashboard";
import Datasets from "@/pages/admin/Datasets";
import InstitutionSettings from "@/pages/admin/InstitutionSettings";
import Models from "@/pages/admin/Models";
import Students from "@/pages/admin/Students";
import ActivityLog from "@/pages/platform/ActivityLog";
import CollegeAdmins from "@/pages/platform/CollegeAdmins";
import DemoEnvironment from "@/pages/platform/DemoEnvironment";
import CollegeManagement from "@/pages/platform/CollegeManagement";
import PlatformDashboard from "@/pages/platform/PlatformDashboard";
import Users from "@/pages/platform/Users";
import CollegeAdminRegistration from "@/pages/public/CollegeAdminRegistration";
import DemoMode from "@/pages/public/DemoMode";
import Landing from "@/pages/public/Landing";
import { ForgotPassword, ResetPassword } from "@/pages/public/PasswordReset";
import SignIn from "@/pages/public/SignIn";
import SignUp from "@/pages/public/SignUp";
import StudentRegistration from "@/pages/public/StudentRegistration";
import Evaluation from "@/pages/research/Evaluation";
import RunDetail from "@/pages/research/RunDetail";
import Chat from "@/pages/student/Chat";
import Courses from "@/pages/student/Courses";
import History from "@/pages/student/History";
import Prerequisites from "@/pages/student/Prerequisites";
import Profile from "@/pages/student/Profile";
import StudentDashboard from "@/pages/student/StudentDashboard";
import type { Role } from "@/types";

/** Frontend guard for navigation only; every API endpoint checks role and college on the server as well. */
function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <Spinner className="h-dvh" label="Restoring your session" />;
  if (!user) return <Navigate to={`/signin?portal=${role}`} replace state={{ from: location.pathname }} />;
  if (user.role !== role) return <Navigate to={homeFor(user.role)} replace />;
  return <>{children}</>;
}

function PublicOnly({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <Spinner className="h-dvh" />;
  if (user) return <Navigate to={homeFor(user.role)} replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route element={<PublicLayout />}>
        <Route path="/" element={<Landing />} />
        <Route path="/signin" element={<PublicOnly><SignIn /></PublicOnly>} />
        <Route path="/signup" element={<PublicOnly><SignUp /></PublicOnly>} />
        <Route path="/signup/student" element={<PublicOnly><StudentRegistration /></PublicOnly>} />
        <Route path="/signup/college" element={<PublicOnly><CollegeAdminRegistration /></PublicOnly>} />
        <Route path="/forgot-password" element={<PublicOnly><ForgotPassword /></PublicOnly>} />
        <Route path="/reset-password" element={<ResetPassword />} />
        <Route path="/demo" element={<PublicOnly><DemoMode /></PublicOnly>} />
        <Route path="/login" element={<Navigate to="/signin" replace />} />
        <Route path="/register" element={<Navigate to="/signup/student" replace />} />
        <Route path="/register/institution" element={<Navigate to="/signup/college" replace />} />
      </Route>

      <Route path="/app" element={<RequireRole role="student"><AppShell /></RequireRole>}>
        <Route index element={<StudentDashboard />} />
        <Route path="chat" element={<Chat />} />
        <Route path="chat/:sessionId" element={<Chat />} />
        <Route path="history" element={<History basePath="/app" />} />
        <Route path="courses" element={<Courses basePath="/app" />} />
        <Route path="prerequisites" element={<Prerequisites />} />
        <Route path="prerequisites/:code" element={<Prerequisites />} />
        <Route path="profile" element={<Profile />} />
      </Route>

      <Route path="/admin" element={<RequireRole role="college_admin"><AppShell /></RequireRole>}>
        <Route index element={<AdminDashboard />} />
        <Route path="datasets" element={<Datasets />} />
        <Route path="students" element={<Students />} />
        <Route path="models" element={<Models />} />
        <Route path="settings" element={<InstitutionSettings />} />
        <Route path="evaluation" element={<Evaluation />} />
        <Route path="evaluation/runs/:runId" element={<RunDetail />} />
        <Route path="chat" element={<Chat />} />
        <Route path="chat/:sessionId" element={<Chat />} />
        <Route path="courses" element={<Courses basePath="/admin" />} />
        <Route path="prerequisites/:code" element={<Prerequisites />} />
        <Route path="profile" element={<Profile />} />
      </Route>

      <Route path="/platform" element={<RequireRole role="super_admin"><AppShell /></RequireRole>}>
        <Route index element={<PlatformDashboard />} />
        <Route path="colleges" element={<CollegeManagement />} />
        <Route path="applications" element={<Navigate to="/platform/colleges?tab=pending" replace />} />
        <Route path="institutions" element={<Navigate to="/platform/colleges" replace />} />
        <Route path="admins" element={<CollegeAdmins />} />
        <Route path="users" element={<Users />} />
        <Route path="activity" element={<ActivityLog />} />
        <Route path="demo" element={<DemoEnvironment />} />
        <Route path="monitoring" element={<Navigate to="/platform" replace />} />
        <Route path="profile" element={<Profile />} />
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

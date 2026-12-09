import { Building2, GraduationCap } from "lucide-react";
import { Link } from "react-router-dom";
import { AuthLayout, RoleCard } from "@/components/auth";

export default function SignUp() {
  return (
    <AuthLayout wide title="Join AcademicAdvisor" subtitle="Students join a college that is already on the platform. A college registers once; after approval its administrators add data and its students sign up."
      footer={<>Already have an account? <Link to="/signin" className="text-accent hover:text-accent-hover">Sign in</Link></>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <RoleCard to="/signup/student" icon={<GraduationCap className="h-5 w-5" />} title="Student Registration"
          text="For students of an institution that is already registered on AcademicAdvisor."
          points={["Select your college", "Register with your institutional email and student ID", "Confirm the email and enter your college's environment"]} />
        <RoleCard to="/signup/college" icon={<Building2 className="h-5 w-5" />} title="Register Your College"
          text="For an institution that wants to join the platform. Each college registers only once."
          points={["Submit your institution's details and contact", "The platform administrator reviews the application", "Once approved, set up domains, datasets and students"]} />
      </div>
    </AuthLayout>
  );
}

import { useAuth } from "@/contexts/AuthContext";

/** Route prefix of the signed-in user's workspace. */
export function useBasePath(): "/app" | "/admin" | "/platform" {
  const { user } = useAuth();
  if (user?.role === "college_admin") return "/admin";
  if (user?.role === "super_admin") return "/platform";
  return "/app";
}

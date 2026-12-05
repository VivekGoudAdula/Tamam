import { Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { NotAllowedPage } from "../pages/NotAllowedPage";
import type { Role } from "../types/auth";

interface ProtectedRouteProps {
  allowedRoles: Role[];
  children: React.ReactNode;
}

/**
 * Guard a route by requiring an active session and an allowed user role.
 */
export function ProtectedRoute({ allowedRoles, children }: ProtectedRouteProps) {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center p-6">
        <p className="text-sm text-slate-400">Loading session...</p>
      </main>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (!allowedRoles.includes(user.role)) {
    return <NotAllowedPage />;
  }

  return <>{children}</>;
}

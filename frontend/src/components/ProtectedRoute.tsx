import { KeyRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { ApiError } from "../lib/api";
import { NotAllowedPage } from "../pages/NotAllowedPage";
import type { Role } from "../types/auth";
import { Button, Input } from "./ui";

interface ProtectedRouteProps {
  allowedRoles: Role[];
  children: React.ReactNode;
}

/**
 * Full-screen gate requiring users with a temporary password to set a new password
 * before accessing their dashboard.
 */
function ForcePasswordChangeGate() {
  const { user, changePassword, logout } = useAuth();
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    if (newPassword.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      await changePassword(null, newPassword);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update password.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-navy-950 px-6 py-12 text-ivory">
      <div className="w-full max-w-md rounded-2xl border border-gold-500/25 bg-navy-900/90 p-7 shadow-2xl">
        <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-gold-500/30 bg-navy-950 text-gold-300">
          <KeyRound className="h-5 w-5" />
        </div>
        <h1 className="mt-4 font-display text-2xl font-semibold text-ivory">
          Set your new password
        </h1>
        <p className="mt-1 text-xs text-slate-300">
          Signed in as <span className="font-semibold text-ivory">{user?.email}</span>. You must
          replace your temporary password before opening the dashboard.
        </p>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-4">
          <Input
            id="force-new-password"
            label="New password (min 8 characters)"
            tone="dark"
            type="password"
            required
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
          <Input
            id="force-confirm-password"
            label="Confirm new password"
            tone="dark"
            type="password"
            required
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
          />

          {error && (
            <p className="rounded-xl border border-danger/40 bg-danger/15 px-3 py-2 text-xs text-rose-200">
              {error}
            </p>
          )}

          <Button type="submit" disabled={submitting} className="w-full">
            {submitting ? "Updating password..." : "Save password & continue"}
          </Button>
          <Button type="button" variant="ghost" onClick={logout} className="w-full text-slate-300">
            Sign out
          </Button>
        </form>
      </div>
    </main>
  );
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

  if (user.must_change_password && !user.support_view) {
    return <ForcePasswordChangeGate />;
  }

  return <>{children}</>;
}

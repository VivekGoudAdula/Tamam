import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button, Card, Input, Toast } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError } from "../lib/api";
import { getHomePathForRole } from "../types/auth";

/**
 * Staff invite activation page (/invite/:token) where an invited team member sets their password.
 */
export function InvitePage() {
  const { token } = useParams<{ token: string }>();
  const { acceptInvite } = useAuth();
  const navigate = useNavigate();

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (!token) {
      setError("Invalid invite link.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const user = await acceptInvite(token, password);
      navigate(getHomePathForRole(user.role), { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Invalid or expired invite link.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-navy-950 p-6 text-ivory">
      <Card tone="dark" className="w-full max-w-sm">
        <h1 className="font-display text-2xl font-semibold text-gold-300">Activate staff account</h1>
        <p className="mt-1 text-xs text-slate-300">
          Set your password to join Al Noor Grand Dubai on Tamam.
        </p>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
          <Input
            id="invite_password"
            label="New password"
            tone="dark"
            type="password"
            required
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <Input
            id="invite_confirm"
            label="Confirm password"
            tone="dark"
            type="password"
            required
            minLength={8}
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
          />

          {error && <Toast tone="danger" message={error} />}

          <Button type="submit" disabled={submitting} className="w-full">
            {submitting ? "Activating..." : "Set password & sign in"}
          </Button>
        </form>

        <div className="mt-5 border-t border-gold-500/20 pt-4 text-center">
          <Link to="/login" className="text-xs text-gold-300 hover:underline">
            Back to sign in
          </Link>
        </div>
      </Card>
    </main>
  );
}

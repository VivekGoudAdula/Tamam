import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { Button, Card, Input } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError } from "../lib/api";
import { getHomePathForRole } from "../types/auth";

/**
 * Login page for Tamam users (guest, staff, manager).
 */
export function LoginPage() {
  const { user, loading, login } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (!loading && user) {
    return <Navigate to={getHomePathForRole(user.role)} replace />;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const loggedInUser = await login(email, password);
      navigate(getHomePathForRole(loggedInUser.role), { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to reach the server");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-navy-950 p-6 text-ivory">
      <div className="mb-6 flex items-baseline gap-2.5">
        <Link to="/" className="font-display text-3xl font-semibold tracking-tight text-ivory">
          Tamam
        </Link>
        <span lang="ar" dir="rtl" className="font-arabic text-lg text-gold-300">
          تمام
        </span>
      </div>

      <Card tone="dark" className="w-full max-w-sm">
        <h1 className="font-display text-2xl font-semibold text-ivory">Welcome back</h1>
        <p className="mt-1 text-xs text-slate-300">Sign in to Al Noor Grand Dubai</p>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-4">
          <Input
            id="email"
            label="Email"
            tone="dark"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="name@tamam.hotel"
          />

          <Input
            id="password"
            label="Password"
            tone="dark"
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />

          {error && (
            <p className="rounded-xl border border-danger/40 bg-danger/15 px-3 py-2 text-xs text-rose-200">
              {error}
            </p>
          )}

          <Button type="submit" disabled={submitting} className="w-full">
            {submitting ? "Signing in..." : "Sign in"}
          </Button>
        </form>

        <div className="mt-5 border-t border-gold-500/20 pt-4 text-center">
          <Link to="/" className="text-xs text-gold-300 hover:underline">
            Back to overview
          </Link>
        </div>
      </Card>
    </main>
  );
}

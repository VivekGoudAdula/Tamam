import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Button, Card, Input, Toast } from "../components/ui";
import { ApiError, apiRequest } from "../lib/api";

interface InviteInfo {
  valid: boolean;
  purpose: "invite" | "reset";
  name: string;
  role: string;
  email_masked: string;
  hotel_name: string;
}

/**
 * Account activation & password reset page (/accept-invite?token=... and /invite/:token).
 */
export function InvitePage() {
  const { token: paramToken } = useParams<{ token: string }>();
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token") || paramToken || "";
  const navigate = useNavigate();

  const [info, setInfo] = useState<InviteInfo | null>(null);
  const [checking, setChecking] = useState(true);
  const [invalidMsg, setInvalidMsg] = useState<string | null>(null);

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!token) {
      setInvalidMsg("This link has expired or has already been used. Ask your manager to resend.");
      setChecking(false);
      return;
    }
    let active = true;
    apiRequest<InviteInfo>(`/auth/invite-info?token=${encodeURIComponent(token)}`, {
      skipAuthRedirect: true,
    })
      .then((res) => {
        if (active) setInfo(res);
      })
      .catch((err) => {
        if (active) {
          setInvalidMsg(
            err instanceof ApiError
              ? err.message
              : "This link has expired or has already been used. Ask your manager to resend.",
          );
        }
      })
      .finally(() => {
        if (active) setChecking(false);
      });
    return () => {
      active = false;
    };
  }, [token]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (!token) {
      setError("Invalid link.");
      return;
    }
    if (password.length < 8 || !/[a-zA-Z]/.test(password) || !/\d/.test(password)) {
      setError("Password must be at least 8 characters and include a letter and a number.");
      return;
    }
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      await apiRequest("/auth/accept-invite", {
        method: "POST",
        body: JSON.stringify({ token, password }),
        skipAuthRedirect: true,
      });
      navigate("/login", { replace: true });
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "This link has expired or has already been used. Ask your manager to resend.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-navy-950 p-6 text-ivory">
      <Card tone="dark" className="w-full max-w-sm">
        <h1 className="font-display text-2xl font-semibold text-gold-300">
          {info?.purpose === "reset" ? "Reset your password" : "Set your password"}
        </h1>

        {checking ? (
          <p className="mt-3 text-xs text-slate-300">Verifying link...</p>
        ) : invalidMsg ? (
          <div className="mt-4 space-y-4">
            <Toast tone="danger" message={invalidMsg} />
            <Link to="/login" className="block text-center text-xs text-gold-300 hover:underline">
              Back to sign in
            </Link>
          </div>
        ) : (
          <>
            <p className="mt-1 text-xs text-slate-300">
              {info?.hotel_name} · {info?.role} ({info?.email_masked})
            </p>
            <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
              <Input
                id="invite_password"
                label="New password (8+ chars, letter & number)"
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
                {submitting ? "Saving..." : "Set password & go to login"}
              </Button>
            </form>

            <div className="mt-5 border-t border-gold-500/20 pt-4 text-center">
              <Link to="/login" className="text-xs text-gold-300 hover:underline">
                Back to sign in
              </Link>
            </div>
          </>
        )}
      </Card>
    </main>
  );
}

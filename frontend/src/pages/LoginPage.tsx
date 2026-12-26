import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { Button, Card, Input, Modal } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError, apiRequest } from "../lib/api";
import { getHomePathForRole } from "../types/auth";

type LoginMode = "stay" | "staff";

/**
 * Login page supporting passwordless Guest Stay access and Staff/Manager login.
 */
export function LoginPage() {
  const { slug } = useParams<{ slug?: string }>();
  const { user, loading, login, stayLogin } = useAuth();
  const navigate = useNavigate();

  const [mode, setMode] = useState<LoginMode>("stay");
  const [bookingCode, setBookingCode] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [forgotOpen, setForgotOpen] = useState(false);
  const [forgotEmail, setForgotEmail] = useState("");
  const [forgotMsg, setForgotMsg] = useState<string | null>(null);
  const [forgotBusy, setForgotBusy] = useState(false);

  if (!loading && user) {
    return <Navigate to={getHomePathForRole(user.role)} replace />;
  }

  async function handleStaySubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const loggedInUser = await stayLogin({
        bookingCode: bookingCode.trim(),
        lastName: lastName.trim(),
        hotelSlug: slug,
      });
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

  async function handleStaffSubmit(event: FormEvent<HTMLFormElement>) {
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
    <main className="relative grid min-h-[100svh] bg-navy-950 text-ivory lg:grid-cols-2">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 left-0 hidden w-[62%] bg-cover bg-center lg:block"
        style={{
          backgroundImage: "url('/loginbg.png')",
          maskImage: "linear-gradient(to right, black 48%, transparent 100%)",
        }}
      />

      <section className="relative flex flex-col items-center justify-center px-5 py-10 lg:col-start-2">
        <Link to="/" className="mb-8 flex items-baseline gap-3">
          <span className="font-display text-4xl font-semibold tracking-tight text-ivory">
            Tamam
          </span>
          <span lang="ar" dir="rtl" className="font-arabic text-lg text-gold-300">
            تمام
          </span>
        </Link>

        <Card tone="dark" className="card-gold-glow w-full max-w-sm">
          <div className="grid grid-cols-2 gap-1 rounded-full border border-gold-500/20 bg-navy-950/70 p-1">
            <button
              type="button"
              onClick={() => {
                setMode("stay");
                setError(null);
              }}
              className={`min-h-[40px] rounded-full text-xs font-semibold transition ${
                mode === "stay" ? "bg-gold-500 text-navy-950" : "text-slate-300 hover:text-ivory"
              }`}
            >
              Guest Stay
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("staff");
                setError(null);
              }}
              className={`min-h-[40px] rounded-full text-xs font-semibold transition ${
                mode === "staff" ? "bg-gold-500 text-navy-950" : "text-slate-300 hover:text-ivory"
              }`}
            >
              Staff &amp; Manager
            </button>
          </div>

          {mode === "stay" ? (
            <>
              <h1 className="mt-5 font-display text-2xl font-semibold text-ivory">
                Access your stay
              </h1>
              <p className="mt-1 text-xs text-slate-300">
                Enter your booking code and last name, or scan the QR code in your room.
              </p>

              <form onSubmit={(e) => void handleStaySubmit(e)} className="mt-6 space-y-4">
                <Input
                  id="booking_code"
                  label="Booking code"
                  tone="dark"
                  type="text"
                  required
                  autoComplete="off"
                  value={bookingCode}
                  onChange={(e) => setBookingCode(e.target.value)}
                  placeholder="TM-1001"
                />

                <Input
                  id="last_name"
                  label="Last name"
                  tone="dark"
                  type="text"
                  required
                  autoComplete="family-name"
                  value={lastName}
                  onChange={(e) => setLastName(e.target.value)}
                  placeholder="Al Mansoori"
                />

                {error && (
                  <p className="rounded-xl border border-danger/40 bg-danger/15 px-3 py-2 text-xs text-rose-200">
                    {error}
                  </p>
                )}

                <Button type="submit" disabled={submitting} className="w-full">
                  {submitting ? "Verifying stay..." : "Open concierge"}
                </Button>
              </form>
            </>
          ) : (
            <>
              <h1 className="mt-5 font-display text-2xl font-semibold text-ivory">Team sign in</h1>
              <p className="mt-1 text-xs text-slate-300">
                Staff and manager portal
              </p>

              <form onSubmit={(e) => void handleStaffSubmit(e)} className="mt-6 space-y-4">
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
                <div className="text-right">
                  <button
                    type="button"
                    onClick={() => {
                      setForgotEmail(email);
                      setForgotMsg(null);
                      setForgotOpen(true);
                    }}
                    className="text-xs text-gold-300 hover:underline"
                  >
                    Forgot password?
                  </button>
                </div>
              </form>
            </>
          )}

          <Modal
            open={forgotOpen}
            onClose={() => setForgotOpen(false)}
            title="Forgot password"
            subtitle="Enter your email to receive a 1-hour password reset link."
          >
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setForgotBusy(true);
                setForgotMsg(null);
                try {
                  const res = await apiRequest<{ message: string }>("/auth/forgot-password", {
                    method: "POST",
                    body: JSON.stringify({ email: forgotEmail.trim() }),
                    skipAuthRedirect: true,
                  });
                  setForgotMsg(res.message);
                } catch (err) {
                  setForgotMsg(err instanceof ApiError ? err.message : "Unable to process request.");
                } finally {
                  setForgotBusy(false);
                }
              }}
              className="space-y-3"
            >
              <Input
                label="Email"
                tone="dark"
                type="email"
                required
                value={forgotEmail}
                onChange={(e) => setForgotEmail(e.target.value)}
              />
              {forgotMsg && (
                <p className="rounded-xl border border-gold-500/30 bg-navy-950 px-3 py-2 text-xs text-gold-200">
                  {forgotMsg}
                </p>
              )}
              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" onClick={() => setForgotOpen(false)}>
                  Close
                </Button>
                <Button type="submit" disabled={forgotBusy}>
                  {forgotBusy ? "Sending..." : "Send reset link"}
                </Button>
              </div>
            </form>
          </Modal>

          <div className="mt-5 border-t border-gold-500/20 pt-4 text-center">
            <Link to="/" className="text-xs text-gold-300 hover:underline">
              Back to overview
            </Link>
          </div>
        </Card>
      </section>
    </main>
  );
}

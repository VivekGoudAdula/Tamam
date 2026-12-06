import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button, Card, Toast } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError } from "../lib/api";

/**
 * Room QR landing route (/s/:token) that exchanges a signed stay token for a guest session.
 */
export function StayLinkPage() {
  const { token } = useParams<{ token: string }>();
  const { stayLogin } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function verify() {
      if (!token) {
        setError("Unable to verify stay access. Please check your details or contact reception.");
        return;
      }
      try {
        await stayLogin({ token });
        if (active) {
          navigate("/guest", { replace: true });
        }
      } catch (err) {
        if (active) {
          setError(
            err instanceof ApiError
              ? err.message
              : "Unable to verify stay access. Please check your details or contact reception.",
          );
        }
      }
    }
    void verify();
    return () => {
      active = false;
    };
  }, [token, stayLogin, navigate]);

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-navy-950 p-6 text-ivory">
      <Card tone="dark" className="w-full max-w-sm text-center">
        <h1 className="font-display text-2xl font-semibold text-gold-300">Al Noor Grand Dubai</h1>
        {!error ? (
          <p className="mt-3 text-sm text-slate-300">Opening your stay concierge...</p>
        ) : (
          <div className="mt-4 space-y-4 text-left">
            <Toast tone="danger" message={error} />
            <Link to="/login" className="block">
              <Button className="w-full">Enter booking code instead</Button>
            </Link>
          </div>
        )}
      </Card>
    </main>
  );
}

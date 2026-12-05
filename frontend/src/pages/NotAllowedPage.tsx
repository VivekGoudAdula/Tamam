import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { getHomePathForRole } from "../types/auth";

/**
 * Displayed when an authenticated user navigates to a route outside their role.
 */
export function NotAllowedPage() {
  const { user, logout } = useAuth();
  const homePath = user ? getHomePathForRole(user.role) : "/login";

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <section className="w-full max-w-sm rounded-xl border border-slate-800 bg-slate-900 p-6 text-center shadow-lg">
        <h1 className="text-xl font-semibold text-rose-400">Not allowed</h1>
        <p className="mt-2 text-sm text-slate-400">
          Your account ({user?.role}) does not have access to this page.
        </p>

        <div className="mt-6 flex flex-col gap-2">
          <Link
            to={homePath}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-500"
          >
            Go to my home
          </Link>
          <button
            type="button"
            onClick={logout}
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700"
          >
            Log out
          </button>
        </div>
      </section>
    </main>
  );
}

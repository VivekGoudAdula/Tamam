import { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { apiRequest } from "../lib/api";

interface RoleHomePageProps {
  title: string;
  endpoint: string;
}

/**
 * Simple role-specific landing page showing the user's name, role, and logout button.
 */
export function RoleHomePage({ title, endpoint }: RoleHomePageProps) {
  const { user, logout } = useAuth();
  const [serverMessage, setServerMessage] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function loadData() {
      try {
        const data = await apiRequest<{ message?: string }>(endpoint);
        if (active && data.message) {
          setServerMessage(data.message);
        }
      } catch {
        // 401 is handled globally by AuthProvider; ignore other errors here.
      }
    }
    void loadData();
    return () => {
      active = false;
    };
  }, [endpoint]);

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <section className="w-full max-w-md rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-lg">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-semibold tracking-tight text-white">Tamam</h1>
          <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium uppercase text-emerald-400">
            {user?.role}
          </span>
        </div>

        <p className="mt-1 text-sm text-slate-400">{title}</p>

        <div className="mt-6 space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Name</span>
            <span className="font-medium text-slate-100">{user?.name}</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Role</span>
            <span className="font-mono text-slate-200">{user?.role}</span>
          </div>
          {serverMessage && (
            <p className="pt-2 text-xs text-slate-400">{serverMessage}</p>
          )}
        </div>

        <button
          type="button"
          onClick={logout}
          className="mt-5 w-full rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-700"
        >
          Log out
        </button>
      </section>
    </main>
  );
}

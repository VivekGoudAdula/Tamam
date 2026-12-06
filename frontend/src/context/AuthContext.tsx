import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import {
  apiRequest,
  clearStoredToken,
  getStoredToken,
  setStoredToken,
  setUnauthorizedHandler,
} from "../lib/api";
import type { LoginResponse, Role, User } from "../types/auth";

interface StayLoginParams {
  bookingCode?: string;
  lastName?: string;
  token?: string;
  hotelSlug?: string;
}

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<User>;
  stayLogin: (params: StayLoginParams) => Promise<User>;
  acceptInvite: (token: string, password: string) => Promise<User>;
  changePassword: (currentPassword: string | null, newPassword: string) => Promise<User>;
  demoLogin: (role: Exclude<Role, "super_admin">, hotelSlug?: string) => Promise<User>;
  switchSessionToken: (token: string) => Promise<User>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);
const PLATFORM_RETURN_KEY = "tamam_platform_return_token";

/**
 * Provides authentication state, session restoration, support-view switching, and 401 handling.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  const logout = useCallback(() => {
    window.sessionStorage.removeItem(PLATFORM_RETURN_KEY);
    clearStoredToken();
    setUser(null);
    navigate("/login", { replace: true });
  }, [navigate]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      navigate("/login", { replace: true });
    });
    return () => setUnauthorizedHandler(null);
  }, [navigate]);

  useEffect(() => {
    async function restoreSession() {
      const token = getStoredToken();
      if (!token) {
        setLoading(false);
        return;
      }

      try {
        const currentUser = await apiRequest<User>("/auth/me", { skipAuthRedirect: true });
        setUser(currentUser);
      } catch {
        clearStoredToken();
        setUser(null);
      } finally {
        setLoading(false);
      }
    }

    void restoreSession();
  }, []);

  const login = useCallback(async (email: string, password: string): Promise<User> => {
    const auth = await apiRequest<LoginResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
      skipAuthRedirect: true,
    });
    setStoredToken(auth.access_token);
    const currentUser = await apiRequest<User>("/auth/me");
    setUser(currentUser);
    return currentUser;
  }, []);

  const stayLogin = useCallback(async (params: StayLoginParams): Promise<User> => {
    const auth = await apiRequest<LoginResponse>("/auth/stay-login", {
      method: "POST",
      body: JSON.stringify({
        booking_code: params.bookingCode,
        last_name: params.lastName,
        token: params.token,
        hotel_slug: params.hotelSlug,
      }),
      skipAuthRedirect: true,
    });
    setStoredToken(auth.access_token);
    const currentUser = await apiRequest<User>("/auth/me");
    setUser(currentUser);
    return currentUser;
  }, []);

  const acceptInvite = useCallback(async (token: string, password: string): Promise<User> => {
    const auth = await apiRequest<LoginResponse>("/auth/accept-invite", {
      method: "POST",
      body: JSON.stringify({ token, password }),
      skipAuthRedirect: true,
    });
    setStoredToken(auth.access_token);
    const currentUser = await apiRequest<User>("/auth/me");
    setUser(currentUser);
    return currentUser;
  }, []);

  const changePassword = useCallback(
    async (currentPassword: string | null, newPassword: string): Promise<User> => {
      await apiRequest<{ ok: boolean }>("/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      const currentUser = await apiRequest<User>("/auth/me");
      setUser(currentUser);
      return currentUser;
    },
    [],
  );

  const demoLogin = useCallback(
    async (role: Exclude<Role, "super_admin">, hotelSlug?: string): Promise<User> => {
      const auth = await apiRequest<LoginResponse>("/auth/demo-login", {
        method: "POST",
        body: JSON.stringify({ role, hotel_slug: hotelSlug }),
        skipAuthRedirect: true,
      });
      setStoredToken(auth.access_token);
      const currentUser = await apiRequest<User>("/auth/me");
      setUser(currentUser);
      return currentUser;
    },
    [],
  );

  const switchSessionToken = useCallback(async (nextToken: string): Promise<User> => {
    const current = getStoredToken();
    if (current && !window.sessionStorage.getItem(PLATFORM_RETURN_KEY)) {
      window.sessionStorage.setItem(PLATFORM_RETURN_KEY, current);
    }
    setStoredToken(nextToken);
    const currentUser = await apiRequest<User>("/auth/me");
    setUser(currentUser);
    return currentUser;
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        login,
        stayLogin,
        acceptInvite,
        changePassword,
        demoLogin,
        switchSessionToken,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

/**
 * Access the current authentication context.
 */
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}

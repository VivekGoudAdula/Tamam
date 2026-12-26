export type Role = "super_admin" | "guest" | "staff" | "manager";

export interface User {
  id: string;
  name: string;
  email: string;
  role: Role;
  department: string | null;
  room?: string | null;
  booking_code?: string | null;
  stay_status?: string | null;
  must_change_password?: boolean;
  hotel_id?: string | null;
  hotel_name?: string | null;
  hotel_timezone?: string | null;
  hotel_currency?: string | null;
  support_view?: boolean;
  modules?: {
    core: boolean;
    booking: boolean;
    tables: boolean;
    feedback: boolean;
    leads_concierge: boolean;
    voice?: boolean;
  };
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  name: string;
  role: Role;
  must_change_password?: boolean;
}

export function getHomePathForRole(role: Role): string {
  switch (role) {
    case "super_admin":
      return "/platform";
    case "guest":
      return "/guest";
    case "staff":
      return "/staff";
    case "manager":
      return "/manager";
  }
}

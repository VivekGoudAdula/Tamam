export type Role = "guest" | "staff" | "manager";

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
    case "guest":
      return "/guest";
    case "staff":
      return "/staff";
    case "manager":
      return "/manager";
  }
}

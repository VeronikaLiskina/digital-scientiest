import { apiClient } from "./client";

export interface AuthUser {
  id: number;
  username: string;
  full_name: string | null;
  position: string | null;
  laboratory_id: number | null;
  role: "researcher" | "curator";
  is_active: boolean;
}

export interface AuthResult {
  user: AuthUser;
  csrf_token: string;
}

export type LoginAccount = Pick<AuthUser, "id" | "username" | "full_name" | "role">;

export const authApi = {
  me: () => apiClient.get<AuthResult>("/auth/me"),
  options: () => apiClient.get<{ local_login_available: boolean; display_name: string | null; accounts: LoginAccount[] }>("/auth/options"),
  localLogin: (userId?: number) => apiClient.post<AuthResult>("/auth/local-login", userId === undefined ? {} : { user_id: userId }),
  login: (username: string, password: string) =>
    apiClient.post<AuthResult>("/auth/login", { username, password }),
  logout: () => apiClient.post<void>("/auth/logout", {}),
};

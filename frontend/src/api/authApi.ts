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

export const authApi = {
  me: () => apiClient.get<AuthResult>("/auth/me"),
  options: () => apiClient.get<{ local_login_available: boolean; display_name: string | null }>("/auth/options"),
  localLogin: () => apiClient.post<AuthResult>("/auth/local-login", {}),
  login: (username: string, password: string) =>
    apiClient.post<AuthResult>("/auth/login", { username, password }),
  logout: () => apiClient.post<void>("/auth/logout", {}),
};

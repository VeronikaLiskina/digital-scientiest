import { apiClient } from "./client";
import type { AuthUser } from "./authApi";
import type { Account, AuthorshipClaim } from "./profileApi";

export interface ResearcherInput {
  username: string;
  full_name: string | null;
  password: string;
  role: AuthUser["role"];
  is_author: boolean;
  author_id: number | null;
}

export interface UserUpdate {
  role?: AuthUser["role"];
  is_active?: boolean;
  is_author?: boolean;
  author_id?: number | null;
}
export interface ClaimQueueItem extends AuthorshipClaim {
  username: string;
  full_name: string | null;
  user_active: boolean;
}

export const usersApi = {
  getAll: () => apiClient.get<Account[]>("/users"),
  create: (data: ResearcherInput) => apiClient.post<Account>("/users", data),
  update: (id: number, data: UserUpdate) => apiClient.patch<Account>(`/users/${id}`, data),
  claims: () => apiClient.get<ClaimQueueItem[]>("/users/authorship-claims"),
  review: (id: number, decision: "approved" | "rejected", reason?: string) =>
    apiClient.post<AuthorshipClaim>(`/users/authorship-claims/${id}/review`, { decision, reason }),
};

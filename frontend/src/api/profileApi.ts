import { apiClient } from "./client";
import type { AuthUser } from "./authApi";
import type { Author, Publication } from "../types/entities";

export type AuthorshipStatus = "not_author" | "unlinked" | "pending" | "confirmed" | "rejected";
export interface AuthorshipClaim {
  id: number;
  user_id: number;
  author_id: number | null;
  author_name: string;
  status: "pending" | "approved" | "rejected" | "cancelled";
  reason: string | null;
  reviewer_id: number | null;
  created_at: string;
  reviewed_at: string | null;
}
export interface Account extends AuthUser {
  is_author: boolean;
  author: Author | null;
  authorship_status: AuthorshipStatus;
  claim: AuthorshipClaim | null;
}
export const authorshipLabels: Record<AuthorshipStatus, string> = {
  not_author: "Не является автором",
  unlinked: "Автор не привязан",
  pending: "Ожидает подтверждения",
  confirmed: "Авторство подтверждено",
  rejected: "Заявка отклонена",
};
export const profileApi = {
  get: () => apiClient.get<Account>("/profile"),
  setAuthorship: (is_author: boolean, confirm_unlink = false) =>
    apiClient.patch<Account>("/profile/authorship", { is_author, confirm_unlink }),
  claim: (author_id: number) => apiClient.post<AuthorshipClaim>("/profile/authorship-claims", { author_id }),
  publications: () => apiClient.get<Publication[]>("/profile/publications"),
};

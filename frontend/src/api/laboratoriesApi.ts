import { apiClient } from "./client";
import type { Laboratory } from "../types/entities";
import type { LaboratoryFormData } from "../types/forms";

export const laboratoriesApi = {
  getAll: () => apiClient.get<Laboratory[]>("/laboratories"),
  create: (data: LaboratoryFormData) => apiClient.post<Laboratory>("/laboratories", data),
  update: (id: number, data: Partial<LaboratoryFormData>) =>
    apiClient.patch<Laboratory>(`/laboratories/${id}`, data),
  delete: (id: number) => apiClient.delete<void>(`/laboratories/${id}`),
};

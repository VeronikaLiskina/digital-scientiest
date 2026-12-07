import { apiClient } from "./client";

export interface AISettings {
  provider: "groq" | "openai" | "openrouter" | "api";
  base_url: string;
  model: string;
  enabled: boolean;
  external_transmission_enabled: boolean;
  metadata_ai_enabled: boolean;
  key_configured: boolean;
  server_external_permission: boolean;
  allowed_api_urls: string[];
  configured: boolean;
  connection_ready: boolean;
}
export type AISettingsInput = Pick<AISettings, "provider" | "base_url" | "model" | "enabled" | "external_transmission_enabled" | "metadata_ai_enabled"> & { api_key?: string };
export const aiSettingsApi = {
  get: () => apiClient.get<AISettings>("/ai-settings"),
  save: (data: AISettingsInput) => apiClient.patch<AISettings>("/ai-settings", data),
  disable: () => apiClient.post<AISettings>("/ai-settings/disable", {}),
  remove: () => apiClient.delete<AISettings>("/ai-settings"),
  test: (data: AISettingsInput) => apiClient.post<{ message: string; model: string }>("/ai-settings/test", data),
};

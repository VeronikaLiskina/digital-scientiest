import { useState } from "react";
import { usersApi } from "../../api/usersApi";
import type { ClaimQueueItem } from "../../api/usersApi";

export function ClaimReviewCard({ claim, onReviewed }: { claim: ClaimQueueItem; onReviewed: (id: number) => Promise<void> }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function review(decision: "approved" | "rejected") {
    if (busy) return;
    if (decision === "rejected" && !reason.trim()) { setError("Укажите причину отклонения."); return; }
    setBusy(true); setError("");
    try { await usersApi.review(claim.id, decision, reason.trim()); await onReviewed(claim.id); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Не удалось рассмотреть заявку"); setBusy(false); }
  }
  return <article className="users-page__claim">
    <h3>{claim.full_name || claim.username} ({claim.username}) → {claim.author_name}</h3>
    <p>Подана {new Date(claim.created_at).toLocaleString("ru-RU")}{!claim.user_active ? " · Учётная запись отключена" : ""}</p>
    <label className="form">Причина отклонения<textarea value={reason} maxLength={1000} disabled={busy}
      onChange={event => setReason(event.target.value)} /></label>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="form-actions"><button className="button" disabled={busy || !claim.user_active || claim.author_id === null} type="button" onClick={() => review("approved")}>Подтвердить</button>
      <button className="button button_secondary" disabled={busy} type="button" onClick={() => review("rejected")}>Отклонить</button></div>
  </article>;
}

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";

import { authorsApi } from "../api/authorsApi";
import { laboratoriesApi } from "../api/laboratoriesApi";
import { MultiSelect } from "../components/common/MultiSelect";
import { PageHeader } from "../components/common/PageHeader";
import { DictionaryList } from "../components/dictionaries/DictionaryList";
import type { Author, Laboratory } from "../types/entities";
import type { LaboratoryFormData } from "../types/forms";

const emptyForm: LaboratoryFormData = { name: "", author_ids: [] };

export function LaboratoriesPage({ readOnly = false }: { readOnly?: boolean }) {
  const [laboratories, setLaboratories] = useState<Laboratory[]>([]);
  const [authors, setAuthors] = useState<Author[] | null>(null);
  const [authorsError, setAuthorsError] = useState("");
  const [formData, setFormData] = useState<LaboratoryFormData>(emptyForm);
  const [editingLaboratory, setEditingLaboratory] = useState<Laboratory | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    let active = true;
    laboratoriesApi.getAll()
      .then((data) => {
        if (active) setLaboratories(data);
      })
      .catch(() => {
        if (active) setLoadError("Не удалось загрузить лаборатории. Попробуйте обновить страницу.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    if (!readOnly) {
      authorsApi.getAll()
        .then((data) => { if (active) setAuthors(data); })
        .catch(() => {
          if (active) setAuthorsError("Не удалось загрузить авторов для формы. Обновите страницу.");
        });
    }
    return () => { active = false; };
  }, [readOnly]);

  function resetForm() {
    setEditingLaboratory(null);
    setFormData(emptyForm);
    setError("");
  }

  function startEdit(laboratory: Laboratory) {
    setEditingLaboratory(laboratory);
    setFormData({ name: laboratory.name, author_ids: laboratory.authors.map((author) => author.id) });
    setError("");
    setSuccess("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (!formData.name.trim()) {
      setError("Заполните название лаборатории");
      return;
    }
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const saved = editingLaboratory
        ? await laboratoriesApi.update(editingLaboratory.id, formData)
        : await laboratoriesApi.create(formData);
      setLaboratories((previous) => [...previous.filter((lab) => lab.id !== saved.id), saved]
        .sort((left, right) => left.name.localeCompare(right.name, "ru")));
      setSuccess(editingLaboratory ? "Изменения сохранены." : "Лаборатория добавлена.");
      resetForm();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить лабораторию");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(laboratory: Laboratory) {
    if (busy || !confirm(`Удалить лабораторию «${laboratory.name}»? Авторы и публикации сохранятся.`)) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await laboratoriesApi.delete(laboratory.id);
      setLaboratories((previous) => previous.filter((lab) => lab.id !== laboratory.id));
      if (editingLaboratory?.id === laboratory.id) resetForm();
      setSuccess("Лаборатория удалена.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось удалить лабораторию");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="dictionary-page">
      <PageHeader
        title="Лаборатории"
        description="Лаборатории ИЗК СО РАН и связанные с ними авторы."
        actions={
          <Link className="button button_secondary" to=".." relative="path">
            На главную
          </Link>
        }
      />

      {loading && <p role="status">Загрузка лабораторий…</p>}
      {loadError && <p className="error" role="alert">{loadError}</p>}
      {authorsError && <p className="error" role="alert">{authorsError}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {success && <p role="status">{success}</p>}
      {!loading && !loadError && (
        <div className="dictionary-page__content">
          {!readOnly && authors !== null && (
            <section className="card dictionary-page__form-card">
              <h2>{editingLaboratory ? "Редактирование лаборатории" : "Новая запись"}</h2>
              <form onSubmit={handleSubmit}>
                <fieldset className="form dictionary-page__fields" disabled={busy}>
                  <label>
                    Название лаборатории *
                    <input
                      value={formData.name}
                      onChange={(event) => setFormData((previous) => ({ ...previous, name: event.target.value }))}
                      placeholder="Лаборатория сейсмологии"
                      maxLength={255}
                      required
                    />
                  </label>
                  <MultiSelect
                    key={editingLaboratory?.id ?? "new"}
                    label="Авторы лаборатории"
                    placeholder="Поиск автора по ФИО"
                    values={formData.author_ids}
                    options={authors.map((author) => ({ id: author.id, label: author.full_name }))}
                    onChange={(author_ids) => setFormData((previous) => ({ ...previous, author_ids }))}
                  />
                  <div className="form-actions">
                    <button className="button" type="submit">
                      {busy ? "Сохранение…" : editingLaboratory ? "Сохранить изменения" : "Добавить лабораторию"}
                    </button>
                    {editingLaboratory && (
                      <button className="button button_secondary" type="button" onClick={resetForm}>Отмена</button>
                    )}
                  </div>
                </fieldset>
              </form>
            </section>
          )}
          <DictionaryList
            items={laboratories.map((laboratory) => ({
              id: laboratory.id,
              title: laboratory.name,
              subtitle: laboratory.authors.length
                ? `Авторы: ${laboratory.authors.map((author) => author.full_name).join(", ")}`
                : "Связанных авторов пока нет.",
            }))}
            emptyText="Лаборатории пока не добавлены."
            disabled={busy}
            onEdit={!readOnly && authors !== null ? (item) => {
              const laboratory = laboratories.find((lab) => lab.id === item.id);
              if (laboratory) startEdit(laboratory);
            } : undefined}
            onDelete={!readOnly ? (item) => {
              const laboratory = laboratories.find((lab) => lab.id === item.id);
              if (laboratory) void handleDelete(laboratory);
            } : undefined}
          />
        </div>
      )}
    </section>
  );
}

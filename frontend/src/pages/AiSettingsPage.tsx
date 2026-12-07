import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { aiSettingsApi, type AISettings, type AISettingsInput } from "../api/aiSettingsApi";
import { PageHeader } from "../components/common/PageHeader";

const presets = {
  groq: "https://api.groq.com/openai/v1",
  openai: "https://api.openai.com/v1",
  openrouter: "https://openrouter.ai/api/v1",
  api: "",
};

export function AiSettingsPage() {
  const [config, setConfig] = useState<AISettings | null>(null);
  const [saved, setSaved] = useState<AISettings | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState(false);

  function loadConfig(data: AISettings) {
    setSaved(data);
    setConfig({ ...data, enabled: data.configured ? data.enabled : true });
    setKey("");
  }

  useEffect(() => {
    let active = true;
    aiSettingsApi.get().then(data => { if (active) loadConfig(data); }).catch(e => {
      if (active) { setMessage(e.message); setError(true); }
    });
    return () => { active = false; };
  }, []);

  const endpointChanged = Boolean(saved?.key_configured && config &&
    (saved.provider !== config.provider || saved.base_url.replace(/\/+$/, "") !== config.base_url.replace(/\/+$/, "")));

  function payload(): AISettingsInput {
    const { provider, base_url, model, enabled, external_transmission_enabled, metadata_ai_enabled } = config!;
    return { provider, base_url, model, enabled, external_transmission_enabled, metadata_ai_enabled,
      ...(key.trim() ? { api_key: key.trim() } : {}) };
  }

  async function run(action: "save" | "test" | "delete") {
    if (!config) return;
    setBusy(true); setMessage(""); setError(false);
    try {
      if (action === "test") {
        setMessage((await aiSettingsApi.test(payload())).message);
      } else if (action === "delete") {
        loadConfig(await aiSettingsApi.remove());
        setMessage("Подключение удалено: ключ, поставщик и выбранная модель сброшены.");
      } else {
        const data = await aiSettingsApi.save(payload());
        loadConfig(data);
        setMessage(data.connection_ready
          ? "Сохранено. Следующий ответ ассистента будет сформирован выбранной моделью."
          : "Подключение сохранено. Для генерации ответов должны быть включены API и разрешение передачи данных.");
      }
    } catch (e) {
      setError(true);
      setMessage(e instanceof Error ? e.message : "Не удалось выполнить действие");
    } finally { setBusy(false); }
  }

  return <section className="dictionary-page ai-settings-page">
    <PageHeader title="Настройки ИИ" description="Ваше подключение языковой модели. Настройки других сотрудников не изменятся."
      actions={<Link className="button button_secondary" to="/assistant">К ассистенту</Link>} />
    {message && <p className={`ai-settings-message${error ? " ai-settings-message_error" : ""}`} role={error ? "alert" : "status"}>{message}</p>}
    {!config && !message && <p role="status">Загрузка настроек…</p>}
    {config && <form className="form card ai-settings-form" onSubmit={e => { e.preventDefault(); void run("save"); }}>
      <div className="ai-settings-form__heading">
        <div><h2>Подключение языковой модели</h2><p>Поменяйте модель и сохраните настройки — перезапуск не нужен.</p></div>
        <span className="ai-settings-form__badge">{saved?.configured ? "Подключение сохранено" : "API не подключён"}</span>
      </div>
      {!config.server_external_permission && <p className="ai-settings-form__notice">Внешняя передача сейчас запрещена владельцем сервера. Вы можете сохранить подключение; проверка API и генерация станут доступны после снятия запрета.</p>}
      <fieldset disabled={busy} className="ai-settings-form__fields">
        <div className="ai-settings-form__grid">
          <label>Поставщик API<select value={config.provider} onChange={e => {
            const provider = e.target.value as AISettings["provider"];
            setKey("");
            setConfig({ ...config, provider, base_url: presets[provider], model: provider === config.provider ? config.model : "" });
          }}><option value="groq">Groq</option><option value="openai">OpenAI</option><option value="openrouter">OpenRouter</option><option value="api">Другой совместимый API</option></select></label>
          <label>Языковая модель<input required maxLength={200} value={config.model} placeholder="Название или ID модели у поставщика" onChange={e => setConfig({ ...config, model: e.target.value })} /></label>
          <label className="ai-settings-form__wide">Адрес API (Base URL)<input type="url" required maxLength={2048} value={config.base_url} placeholder="https://api.example.org/v1" onChange={e => {
            const base_url = e.target.value;
            setKey("");
            setConfig({ ...config, base_url, provider: base_url.replace(/\/+$/, "") === presets[config.provider] ? config.provider : "api" });
          }} /><small>Публичный HTTPS-адрес API, совместимого с OpenAI Chat Completions.</small></label>
          <label className="ai-settings-form__wide">API-ключ<input type="password" autoComplete="new-password" spellCheck={false} required={!saved?.key_configured || endpointChanged} maxLength={4096}
            value={key} placeholder={saved?.key_configured && !endpointChanged ? "Ключ сохранён. Оставьте поле пустым, чтобы использовать его" : "Введите ключ для этого поставщика"} onChange={e => setKey(e.target.value)} />
            <small>{endpointChanged ? "Для нового поставщика или адреса нужен новый ключ." : "Ключ шифруется на сервере и не возвращается в браузер."}</small></label>
        </div>
        <label className="ai-settings-form__toggle"><input type="checkbox" checked={config.enabled} onChange={e => setConfig({ ...config, enabled: e.target.checked })} /> Включить подключение для ассистента</label>
        <label className="ai-settings-form__toggle"><input type="checkbox" disabled={!config.server_external_permission} checked={config.external_transmission_enabled} onChange={e => setConfig({ ...config, external_transmission_enabled: e.target.checked })} /> Разрешить передачу моих вопросов и допущенных к передаче фрагментов публикаций</label>
        <label className="ai-settings-form__toggle"><input type="checkbox" disabled={!config.server_external_permission} checked={config.metadata_ai_enabled} onChange={e => setConfig({ ...config, metadata_ai_enabled: e.target.checked })} /> Использовать эту модель для метаданных при отдельном согласии на конкретный PDF</label>
        <div className="form-actions">
          <button type="button" className="button button_secondary" disabled={!config.server_external_permission} onClick={e => {
            if (e.currentTarget.form?.reportValidity()) void run("test");
          }}>Проверить подключение</button>
          <button className="button">{busy ? "Выполняется…" : "Сохранить"}</button>
          <button type="button" className="button button_danger" onClick={() => void run("delete")}>Удалить подключение</button>
        </div>
      </fieldset>
      <p className="ai-settings-form__hint">Проверка отправляет только короткий служебный запрос и не сохраняет форму. Для сравнения моделей меняйте название модели и сохраняйте подключение перед новым вопросом.</p>
    </form>}
  </section>;
}

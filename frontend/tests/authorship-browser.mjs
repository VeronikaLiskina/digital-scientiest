// Exercise the real production UI in headless Edge with isolated HTTP fixtures.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { resolve, extname, sep } from "node:path";
import { spawn } from "node:child_process";

const root = resolve(import.meta.dirname, "../..");
const dist = resolve(root, "frontend/dist");
const output = resolve(root, "exports/user-authorship-2026-12-08/browser");
await mkdir(output, { recursive: true });
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
const server = createServer(async (req, res) => {
  try {
    const url = new URL(req.url, "http://localhost");
    const file = resolve(dist, url.pathname.startsWith("/assets/") ? url.pathname.slice(1) : "index.html");
    if (!file.startsWith(dist + sep)) throw Error("Invalid asset");
    res.setHeader("Content-Type", { ".html": "text/html", ".js": "application/javascript", ".css": "text/css" }[extname(file)] || "application/octet-stream");
    res.end(await readFile(file));
  } catch { res.writeHead(404); res.end(); }
});
await new Promise(ok => server.listen(0, "127.0.0.1", ok));
const origin = `http://127.0.0.1:${server.address().port}`;
const port = 9334;
const edge = spawn(process.env.EDGE_PATH || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", [
  "--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${resolve(output, 'edge-profile')}`,
  "--no-first-run", "--disable-gpu", "--disable-background-networking", "--disable-sync", "--disable-extensions", "about:blank",
], { windowsHide: true, stdio: "ignore" });
const account = (id, username, role = "researcher") => ({ id, username, full_name: username,
  position: null, laboratory_id: null, role, is_active: true, is_author: false, author: null,
  authorship_status: "not_author", claim: null });
const author = { id: 11, full_name: "Иван Петров", organization: null };
const admin = account(1, "Administrator", "curator"), staff = account(2, "Scientist");
const users = [admin, staff], claims = [], checks = [], exceptions = [], mutations = [];
let user = admin, publications = [], ws, acceptDialog = true, failRefresh = false;
let loginChoices = [admin, staff], loginFailure = false, passwordless = true;
const pub = id => ({ id, title: `Работа ${id}`, year: 2025, publication_type: "article", doi: null,
  language: "ru", status: "processed", source_file_id: null, review_status: "verified", external_sharing_allowed: false,
  authors: [author, { id: 12, full_name: "Анна Иванова" }], topics: [], keywords: [] });
try {
  let tab;
  for (let i = 0; i < 60; i++) {
    try { tab = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })).json(); break; }
    catch { await sleep(200); }
  }
  assert.ok(tab?.webSocketDebuggerUrl, "Edge CDP endpoint unavailable");
  ws = new WebSocket(tab.webSocketDebuggerUrl.replace("localhost", "127.0.0.1"));
  await new Promise((ok, fail) => { ws.addEventListener("open", ok, { once: true }); ws.addEventListener("error", event => fail(event.error || Error(event.message || "CDP WebSocket connection failed")), { once: true }); });
  let id = 0;
  const pending = new Map();
  const send = (method, params = {}) => new Promise((ok, fail) => {
    const requestId = ++id;
    const timer = setTimeout(() => { pending.delete(requestId); fail(Error(`CDP timeout: ${method}`)); }, 15000);
    pending.set(requestId, { ok, fail, timer });
    ws.send(JSON.stringify({ id: requestId, method, params }));
  });
  const fulfill = (requestId, status, value) => send("Fetch.fulfillRequest", { requestId, responseCode: status,
    responseHeaders: Object.entries({ "Content-Type": "application/json", "Access-Control-Allow-Origin": origin,
      "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type, X-CSRF-Token",
      "Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS" }).map(([name, value]) => ({ name, value })),
    body: status === 204 ? "" : Buffer.from(JSON.stringify(value)).toString("base64") });
  ws.addEventListener("message", async event => {
    const message = JSON.parse(event.data);
    if (message.id) {
      const request = pending.get(message.id);
      if (request) { clearTimeout(request.timer); pending.delete(message.id); message.error ? request.fail(Error(message.error.message)) : request.ok(message.result); }
      return;
    }
    if (message.method === "Runtime.exceptionThrown") exceptions.push(message.params.exceptionDetails.text);
    if (message.method === "Page.javascriptDialogOpening") await send("Page.handleJavaScriptDialog", { accept: acceptDialog });
    if (message.method !== "Fetch.requestPaused") return;
    const { requestId, request } = message.params;
    try {
      if (request.url.startsWith(origin + "/")) { await send("Fetch.continueRequest", { requestId }); return; }
      const url = new URL(request.url), path = url.pathname, method = request.method;
      if (url.port !== "8000" || !["localhost", "127.0.0.1"].includes(url.hostname)) { await send("Fetch.failRequest", { requestId, errorReason: "BlockedByClient" }); return; }
      if (method === "OPTIONS") { await fulfill(requestId, 204, null); return; }
      const data = request.postData ? JSON.parse(request.postData) : null;
      if (method !== "GET" && path !== "/api/auth/local-login") {
        assert.equal(request.headers["X-CSRF-Token"] || request.headers["x-csrf-token"], "fixture-csrf");
        mutations.push({ method, path, data });
      }
      if (failRefresh && method === "GET" && ["/api/users", "/api/users/authorship-claims"].includes(path)) {
        await fulfill(requestId, 503, { detail: "Fixture refresh failure" }); return;
      }
      let value, status = 200;
      if (path === "/api/auth/me") { value = user ? { user, csrf_token: "fixture-csrf" } : { detail: "Authentication required" }; status = user ? 200 : 401; }
      else if (path === "/api/auth/options") value = { local_login_available: passwordless && loginChoices.length > 0,
        display_name: null, accounts: passwordless ? loginChoices.map(({ id, username, full_name, role }) => ({ id, username, full_name, role })) : [] };
      else if (path === "/api/auth/local-login") {
        assert.deepEqual(Object.keys(data), ["user_id"]);
        mutations.push({ method, path, data });
        if (loginFailure) { value = { detail: "Temporary connection failure" }; status = 503; }
        else { user = loginChoices.find(u => u.id === data.user_id); assert.ok(user); value = { user, csrf_token: "fixture-csrf" }; }
      }
      else if (path === "/api/auth/logout") { user = null; status = 204; value = null; }
      else if (path === "/api/profile" && method === "GET") value = user;
      else if (path === "/api/authors") value = [author].filter(a => a.full_name.toLowerCase().includes((url.searchParams.get("search") || "").toLowerCase()));
      else if (path === "/api/users" && method === "GET") value = users;
      else if (path === "/api/users/authorship-claims") value = claims.filter(c => c.status === "pending").map(c => ({ ...c, username: staff.username, full_name: staff.full_name, user_active: true }));
      else if (path === "/api/users" && method === "POST") {
        assert.ok(["curator", "researcher"].includes(data.role));
        assert.equal(data.author_id === null || data.is_author, true);
        value = { ...account(users.length + 1, data.username, data.role), full_name: data.full_name,
          is_author: data.is_author, author: data.author_id === author.id ? author : null,
          authorship_status: data.author_id ? "confirmed" : data.is_author ? "unlinked" : "not_author" };
        users.push(value); status = 201;
      } else if (/^\/api\/users\/\d+$/.test(path) && method === "PATCH") {
        value = users.find(u => u.id === Number(path.split("/").at(-1)));
        Object.assign(value, data);
        if ("author_id" in data || data.is_author === false) value.author = data.is_author === false ? null : data.author_id === author.id ? author : null;
        value.authorship_status = value.author ? "confirmed" : value.is_author ? "unlinked" : "not_author";
        failRefresh = true;
      } else if (path === "/api/profile/authorship" && method === "PATCH") {
        assert.deepEqual(Object.keys(data).sort(), ["confirm_unlink", "is_author"]);
        if (!data.is_author) {
          assert.ok(!user.author && user.authorship_status !== "pending" || data.confirm_unlink);
          user.author = null;
          for (const claim of claims.filter(c => c.user_id === user.id && c.status === "pending")) claim.status = "cancelled";
        }
        user.is_author = data.is_author;
        user.authorship_status = user.author ? "confirmed" : data.is_author ? "unlinked" : "not_author";
        value = user;
      } else if (path === "/api/profile/authorship-claims" && method === "POST") {
        assert.deepEqual(Object.keys(data), ["author_id"]); assert.equal(data.author_id, 11);
        value = { id: claims.length + 1, user_id: user.id, author_id: 11, author_name: author.full_name,
          status: "pending", reason: null, reviewer_id: null, created_at: "2026-12-08T10:00:00Z", reviewed_at: null };
        claims.push(value); user.is_author = true; user.authorship_status = "pending"; user.claim = value; status = 201;
      } else if (/\/authorship-claims\/\d+\/review$/.test(path)) {
        value = claims.find(c => c.id === Number(path.split("/").at(-2)));
        assert.ok(value && value.status === "pending"); assert.ok(data.decision !== "rejected" || data.reason.trim());
        value.status = data.decision; value.reason = data.reason || null; staff.claim = value;
        staff.authorship_status = data.decision === "approved" ? "confirmed" : "rejected";
        if (data.decision === "approved") { staff.author = author; failRefresh = true; }
      } else if (path === "/api/profile/publications") { assert.ok(user.author); value = publications; }
      else throw Error(`Unexpected request: ${method} ${path}`);
      await fulfill(requestId, status, value);
    } catch (error) { exceptions.push(error.message); await fulfill(requestId, 500, { detail: error.message }); }
  });
  await send("Page.enable"); await send("Runtime.enable"); await send("Fetch.enable", { patterns: [{ urlPattern: "*" }] });
  await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false });
  const evaluate = async expression => {
    const result = await send("Runtime.evaluate", { expression, returnByValue: true });
    if (result.exceptionDetails) throw Error(result.exceptionDetails.text);
    return result.result.value;
  };
  const until = async expression => {
    for (let i = 0; i < 100; i++) { if (await evaluate(expression)) return; await sleep(100); }
    throw Error(`UI condition not met: ${expression}; ${exceptions.join('; ')}`);
  };
  const click = text => evaluate(`[...document.querySelectorAll('button')].find(e=>e.textContent.trim()===${JSON.stringify(text)})?.click()`);
  const fill = (selector, value) => evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});Object.getOwnPropertyDescriptor(e.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  const select = (selector, value) => evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  const navigate = async path => { await send("Page.navigate", { url: origin + path }); await until("!!document.querySelector('h1')"); };
  const chooseAuthor = async () => { await until("!!document.querySelector('.author-picker select:not(:disabled)')"); await select(".author-picker select", "11"); };
  const create = async username => {
    await fill("input[name=username]", username); await fill("input[name=password]", "dummy password 123");
    await fill("input[name=password_confirmation]", "dummy password 123"); await click("Создать учётную запись");
    await until(`document.body.innerText.includes('Учётная запись «${username}» создана')`);
  };

  await navigate("/admin/users");
  await until("!!document.querySelector('input[name=username]') && !document.querySelector('button[type=submit]').disabled");
  assert.equal(await evaluate("!!document.querySelector('.author-picker')"), false);
  await select("select[name=role]", "curator"); await create("NewAdmin");
  assert.equal(users.at(-1).role, "curator"); assert.equal(users.at(-1).author, null);
  checks.push("create administrator without authorship");
  await select("select[name=is_author]", "yes"); await chooseAuthor(); await create("LinkedStaff");
  assert.equal(users.at(-1).role, "researcher"); assert.equal(users.at(-1).author.id, 11);
  checks.push("create researcher with a confirmed existing author");

  user = staff; await navigate("/profile"); await until("document.body.innerText.includes('Не является автором')");
  assert.equal(await evaluate("!!document.querySelector('input[name=role], select[name=role]')"), false);
  await select(".profile-page select", "yes"); await click("Сохранить авторство");
  await until("document.body.innerText.includes('Автор не привязан')");
  await chooseAuthor(); await click("Отправить заявку"); await until("document.body.innerText.includes('Ожидает подтверждения')");
  assert.equal(staff.author, null); checks.push("self-service sends a claim without binding or changing role");
  acceptDialog = false; await select(".profile-page select", "no"); await click("Сохранить авторство"); await sleep(250);
  assert.equal(staff.authorship_status, "pending");
  acceptDialog = true; await click("Сохранить авторство"); await until("document.body.innerText.includes('Не является автором')");
  checks.push("pending cancellation requires confirmation");
  await select(".profile-page select", "yes"); await chooseAuthor(); await click("Отправить заявку");
  await until("document.body.innerText.includes('Ожидает подтверждения')");

  user = admin; await navigate("/admin/users"); await until("!!document.querySelector('.users-page__claim')");
  await click("Отклонить"); await until("document.body.innerText.includes('Укажите причину отклонения')");
  assert.equal(claims.at(-1).status, "pending");
  await fill(".users-page__claim textarea", "Уточните ФИО автора"); await click("Отклонить"); await until("!document.querySelector('.users-page__claim')");
  user = staff; await navigate("/profile"); await until("document.body.innerText.includes('Уточните ФИО автора')");
  await chooseAuthor(); await click("Отправить заявку"); await until("document.body.innerText.includes('Ожидает подтверждения')");
  checks.push("rejection reason is required and visible; resubmission works");
  user = admin; await navigate("/admin/users"); await until("!!document.querySelector('.users-page__claim')");
  await click("Подтвердить"); await until("!document.querySelector('.users-page__claim')");
  await until("document.body.innerText.includes('Заявка рассмотрена, но')");
  failRefresh = false;
  assert.equal(staff.author.id, 11); checks.push("approval removes pending request");

  user = staff; await navigate("/profile"); await until("!!document.querySelector('a[href=\"/my-publications\"]')");
  publications = [pub(91), pub(92)]; await navigate("/my-publications");
  await until("document.querySelectorAll('.reader-publication-card').length===2");
  assert.deepEqual(await evaluate("[...document.querySelectorAll('.reader-publication-card a')].map(e=>e.getAttribute('href'))"), ["/publications/91", "/publications/92"]);
  assert.ok(await evaluate("document.body.innerText.includes('Анна Иванова')"));
  checks.push("own publications use catalog cards, coauthors and existing detail links");
  publications = []; await navigate("/my-publications"); await until("document.body.innerText.includes('пока нет публикаций')");
  checks.push("empty own-publications state");
  await navigate("/profile"); await until("document.body.innerText.includes('Отвязать автора')");
  acceptDialog = false; await click("Отвязать автора"); await sleep(250); assert.equal(staff.author.id, 11);
  acceptDialog = true; await click("Отвязать автора"); await until("document.body.innerText.includes('Автор отвязан')");
  assert.equal(staff.author, null); assert.equal(await evaluate("!!document.querySelector('a[href=\"/my-publications\"]')"), false);
  checks.push("confirmed unlink requires confirmation and removes own-publications link");
  await navigate("/my-publications"); await until("document.body.innerText.includes('подтвердите связь с автором')");
  checks.push("unlinked account gets guidance instead of publications");

  user = admin; await navigate("/admin/users"); await until("document.querySelectorAll('tbody tr').length===4");
  assert.ok(await evaluate("[...document.querySelectorAll('tbody tr')].find(e=>e.innerText.includes('Scientist')).querySelector('a') !== null"), "editing must be a navigation link");
  const editHref = await evaluate("[...document.querySelectorAll('tbody tr')].find(e=>e.innerText.includes('Scientist')).querySelector('a').getAttribute('href')");
  assert.equal(editHref, "/admin/users/2/edit");
  await evaluate("window.scrollTo(0,document.body.scrollHeight)");
  await evaluate("[...document.querySelectorAll('tbody tr')].find(e=>e.innerText.includes('Scientist')).querySelector('a').click()");
  await until("!!document.querySelector('select[name=edit_role]')");
  assert.equal(await evaluate("location.pathname"), "/admin/users/2/edit");
  assert.equal(await evaluate("!!document.querySelector('input[name=username]')"), false);
  assert.equal(await evaluate("window.scrollY"), 0);
  await navigate("/admin/users/2/edit");
  await until("!!document.querySelector('select[name=edit_role]')");
  await click("Отмена");
  await until("location.pathname==='/admin/users' && !!document.querySelector('input[name=username]')");
  await navigate("/admin/users/2/edit");
  await until("!!document.querySelector('select[name=edit_role]')");
  checks.push("editing has its own reloadable URL, starts at top and cancellation returns to list");
  await select("select[name=edit_role]", "curator"); await select("select[name=edit_is_author]", "yes");
  await chooseAuthor(); await click("Сохранить изменения"); await until("!document.querySelector('select[name=edit_role]')");
  assert.equal(staff.role, "curator"); assert.equal(staff.author.id, 11); checks.push("admin editor changes role and authorship separately");
  await until("location.pathname==='/admin/users' && document.body.innerText.includes('Изменения сохранены, но')");
  checks.push("successful user save returns to list and remains visible when list loading fails");
  failRefresh = false;
  await click("Обновить список");
  await until("[...document.querySelectorAll('tbody tr')].some(e=>e.innerText.includes('Scientist') && e.innerText.includes('Авторство подтверждено') && e.innerText.includes('Администратор'))");
  await navigate("/admin/users/999/edit");
  await until("document.body.innerText.includes('Пользователь не найден')");
  assert.equal(await evaluate("!!document.querySelector('select[name=edit_role]')"), false);
  checks.push("missing user URL shows a clear error without an empty edit form");
  await navigate("/admin/users");
  await until("document.querySelectorAll('tbody tr').length===4");
  const screenshot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  await writeFile(resolve(output, "users.png"), Buffer.from(screenshot.data, "base64"));

  // Use fresh identities: earlier account-management scenarios change staff.role.
  const loginAdmin = account(101, "LoginAdmin", "curator"), loginStaff = account(102, "LoginScientist");
  loginChoices = [loginAdmin, loginStaff]; user = null;
  await navigate("/login"); await until("!!document.querySelector('select[name=account]')");
  assert.equal(await evaluate("document.querySelector('button[type=submit]').disabled"), true);
  assert.equal(await evaluate("document.querySelector('details').open"), false);
  await select("select[name=account]", "102"); await click("Войти без пароля");
  await until("location.pathname==='/' && document.body.innerText.includes('LoginScientist')");
  assert.equal(mutations.at(-1).data.user_id, 102);
  checks.push("passwordless selector requires an explicit profile and signs in as the chosen scientist");
  await evaluate("document.querySelector('.profile-button').click()"); await click("Выйти");
  await until("location.pathname==='/login' && !!document.querySelector('select[name=account]')");
  checks.push("passwordless login can log out and return to account selection");
  await select("select[name=account]", "101"); await click("Войти без пароля");
  await until("location.pathname==='/' && document.body.innerText.includes('LoginAdmin')");
  await evaluate("document.querySelector('.profile-button').click()");
  assert.ok(await evaluate("!!document.querySelector('a[href=\"/admin\"]')"));
  checks.push("selected administrator keeps the administrative workspace");

  user = null; loginChoices = [loginStaff]; loginFailure = true;
  await navigate("/login"); await until("document.querySelector('select[name=account]')?.value==='102'");
  await click("Войти без пароля"); await until("!!document.querySelector('[role=alert]')");
  assert.equal(await evaluate("document.querySelector('button[type=submit]').disabled"), false);
  assert.equal(await evaluate("document.querySelector('select[name=account]').value"), "102");
  checks.push("a single account is preselected and a failed login can be retried without losing it");
  loginFailure = false; passwordless = false;
  await navigate("/login"); await until("!!document.querySelector('input[name=password]')");
  assert.equal(await evaluate("!!document.querySelector('select[name=account]')"), false);
  assert.equal(await evaluate("document.querySelector('details').open"), true);
  checks.push("disabled passwordless mode falls back to the existing password form");

  assert.deepEqual(exceptions, []);
  const result = { passed: true, checks, mutations: mutations.length, production_mutations: 0 };
  await writeFile(resolve(output, "result.json"), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result, null, 2));
} finally {
  if (ws?.readyState === WebSocket.OPEN) { ws.send(JSON.stringify({ id: 999999, method: "Browser.close" })); await sleep(300); ws.close(); }
  edge.kill(); server.close();
}

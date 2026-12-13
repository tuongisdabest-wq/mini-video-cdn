// Dashboard CDN Mini: giữ token GitHub ở đây, trình duyệt không bao giờ thấy.
import PAGE from "./app.html";

const CATS = ["long", "normal", "sensitive"];
const ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
const enc = new TextEncoder();
const json = (data, status = 200, headers = {}) =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json", "cache-control": "no-store", ...headers } });

async function sign(env, text) {
  const key = await crypto.subtle.importKey("raw", enc.encode(env.ADMIN_PASSWORD + "|" + env.GH_TOKEN), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(text)))));
}
async function authed(req, env) {
  const m = /(?:^|; )s=(\d+)\.([^;]+)/.exec(req.headers.get("cookie") || "");
  return !!m && +m[1] > Date.now() && m[2] === (await sign(env, m[1]));
}
async function gh(env, path, body) {
  const r = await fetch(`${env.GH_API || "https://api.github.com"}/repos/${env.GH_REPO}/actions/${path}`, {
    method: body ? "POST" : "GET",
    headers: { authorization: `Bearer ${env.GH_TOKEN}`, accept: "application/vnd.github+json", "user-agent": "vcdn-dash" },
    body: body && JSON.stringify(body),
  });
  const text = await r.text();
  if (!r.ok) throw new Error(`GitHub ${r.status}: ${text.slice(0, 200)}`);
  return text ? JSON.parse(text) : {};
}
const run = (env, inputs) => gh(env, "workflows/pipeline.yml/dispatches", { ref: env.GH_REF || "main", inputs });
const slug = (s) => s.toLowerCase().replace(/đ/g, "d").normalize("NFD").replace(/[̀-ͯ]/g, "")
  .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 55).replace(/-$/, "");

async function api(req, env, path) {
  const method = req.method;
  if (method !== "GET" && req.headers.get("origin") !== new URL(req.url).origin) return json({ error: "Sai nguồn gửi" }, 403);
  const body = method === "POST" ? await req.json().catch(() => ({})) : {};

  if (path === "/api/login" && method === "POST") {
    if (env.LIMITER && !(await env.LIMITER.limit({ key: req.headers.get("cf-connecting-ip") || "?" })).success)
      return json({ error: "Thử quá nhiều lần, chờ 1 phút" }, 429);
    // so sánh qua chữ ký để không lộ độ dài hay ký tự đúng
    if ((await sign(env, "p" + String(body.password))) !== (await sign(env, "p" + env.ADMIN_PASSWORD)))
      return json({ error: "Sai mật khẩu" }, 401);
    const exp = String(Date.now() + 7 * 864e5);
    return json({ ok: true }, 200, { "set-cookie": `s=${exp}.${await sign(env, exp)}; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=604800` });
  }
  if (!(await authed(req, env))) return json({ error: "Cần đăng nhập" }, 401);

  if (path === "/api/library" && method === "GET") {
    const r = await fetch(`${env.HUB_URL}/catalog/index.json?t=${Date.now()}`);
    if (r.status === 404) return json({ videos: {} });
    if (!r.ok) throw new Error(`Không đọc được catalog: HTTP ${r.status}`);
    return json(await r.json());
  }
  if (path === "/api/sites" && method === "GET") {
    const r = await fetch(`${env.HUB_URL}/catalog/sites.json?t=${Date.now()}`);
    if (r.status === 404) return json({ sites: [] });
    if (!r.ok) throw new Error(`Không đọc được danh sách site: HTTP ${r.status}`);
    return json(await r.json());
  }
  const retry = /^\/api\/jobs\/(\d+)\/retry$/.exec(path);
  if (retry && method === "POST") {
    await gh(env, `runs/${retry[1]}/rerun`, {});
    return json({ ok: true });
  }
  if (path === "/api/jobs" && method === "GET") {
    const { workflow_runs: runs } = await gh(env, "workflows/pipeline.yml/runs?per_page=15");
    return json(await Promise.all(runs.map(async (r) => {
      const job = { id: r.id, name: r.display_title, status: r.status, conclusion: r.conclusion, url: r.html_url, at: r.created_at, started: r.run_started_at, ended: r.updated_at };
      if (r.status === "in_progress") {
        const steps = (await gh(env, `runs/${r.id}/jobs`)).jobs[0]?.steps || [];
        job.step = steps.find((s) => s.status === "in_progress")?.name;
        job.done = steps.filter((s) => s.status === "completed").length;
        job.total = steps.length;
      }
      return job;
    })));
  }
  const detail = /^\/api\/jobs\/(\d+)$/.exec(path);
  if (detail && method === "GET") {
    const [r, j] = await Promise.all([gh(env, `runs/${detail[1]}`), gh(env, `runs/${detail[1]}/jobs`)]);
    const steps = (j.jobs[0]?.steps || []).map((s) => ({ name: s.name, status: s.status, conclusion: s.conclusion, started: s.started_at, completed: s.completed_at }));
    return json({ id: r.id, name: r.display_title, run_number: r.run_number, status: r.status, conclusion: r.conclusion, url: r.html_url, at: r.created_at, started: r.run_started_at, ended: r.updated_at, steps });
  }
  const cancel = /^\/api\/jobs\/(\d+)\/cancel$/.exec(path);
  if (cancel && method === "POST") {
    await gh(env, `runs/${cancel[1]}/cancel`, {});
    return json({ ok: true });
  }
  if (path === "/api/movies" && method === "POST") {
    const title = String(body.title || "").trim().slice(0, 150);
    let url;
    try { url = new URL(body.drive_url); } catch { return json({ error: "Link không hợp lệ" }, 400); }
    if (!title) return json({ error: "Cần tên phim" }, 400);
    if (url.protocol !== "https:" || !["drive.google.com", "docs.google.com"].includes(url.hostname))
      return json({ error: "Cần link Google Drive" }, 400);
    if (!CATS.includes(body.category) || !["720", "1080"].includes(body.max_height) || !["auto", "multi"].includes(body.mode))
      return json({ error: "Thiếu loại, chất lượng hoặc chế độ" }, 400);
    // đuôi ngẫu nhiên: trùng tên không được đè phim cũ
    const video_id = `${slug(title) || "video"}-${crypto.randomUUID().slice(0, 4)}`;
    await run(env, { action: "add", source_url: url.href, video_id, title, category: body.category, max_height: body.max_height, mode: body.mode });
    return json({ video_id });
  }
  if (path === "/api/relabel" && method === "POST") {
    if (!ID.test(body.id) || !CATS.includes(body.category)) return json({ error: "Dữ liệu không hợp lệ" }, 400);
    await run(env, { action: "relabel", video_id: body.id, category: body.category });
    return json({ ok: true });
  }
  if (path === "/api/backfill" && method === "POST") {
    await run(env, { action: "backfill" });
    return json({ ok: true });
  }
  const del = /^\/api\/movies\/([^/]+)$/.exec(path);
  if (del && method === "DELETE" && ID.test(del[1])) {
    await run(env, { action: "delete", video_id: del[1] });
    return json({ ok: true });
  }
  return json({ error: "Không tìm thấy" }, 404);
}

export default {
  async fetch(req, env) {
    const path = new URL(req.url).pathname;
    if (!env.ADMIN_PASSWORD || !env.GH_TOKEN) return new Response("Chưa cấu hình secret", { status: 503 });
    if (path.startsWith("/api/")) return api(req, env, path).catch((e) => json({ error: e.message }, 502));
    return new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8", "x-frame-options": "DENY", "referrer-policy": "no-referrer" } });
  },
};

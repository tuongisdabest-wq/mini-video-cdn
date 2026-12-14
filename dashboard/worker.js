// Dashboard CDN Mini: giữ token GitHub ở đây, trình duyệt không bao giờ thấy.
import PAGE from "./app.html";

const CATS = ["long", "normal", "sensitive"];
const ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
const enc = new TextEncoder();
const MAX_LINKS = 30;
// ID file Drive: link ?usp=sharing, ?usp=drive_link hay open?id= của cùng một file vẫn là một
const driveId = (u) => ["drive.google.com", "docs.google.com"].includes(u.hostname)
  ? (/\/d\/([\w-]{10,})/.exec(u.pathname) || [])[1] || u.searchParams.get("id") || "" : "";
let jobsCache = { at: 0, data: null };   // nhớ tạm danh sách job: mỗi lần hỏi chi tiết là một request GitHub (hạn mức 5.000/giờ)
const num = (v) => (Number.isInteger(+v) && +v > 0 && +v < 10000 ? +v : 0);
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
  if (method !== "GET") jobsCache.at = 0;   // vừa có thay đổi: lần xem sau lấy bản mới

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
    if (jobsCache.data && Date.now() - jobsCache.at < 8000) return json(jobsCache.data);
    const { workflow_runs: runs } = await gh(env, "workflows/pipeline.yml/runs?per_page=15");
    let detail = 4;   // chỉ hỏi bước đang chạy của vài run đầu; album nhiều tập không làm hết hạn mức GitHub
    const out = await Promise.all(runs.map(async (r) => {
      const job = { id: r.id, name: r.display_title, status: r.status, conclusion: r.conclusion, url: r.html_url, at: r.created_at, started: r.run_started_at, ended: r.updated_at };
      if (r.status === "in_progress" && detail-- > 0) {
        const steps = (await gh(env, `runs/${r.id}/jobs`)).jobs.flatMap((j) => j.steps || []);   // run có 2 job: encode + deploy
        job.step = steps.find((s) => s.status === "in_progress")?.name;
        job.done = steps.filter((s) => s.status === "completed").length;
        job.total = steps.length;
      }
      return job;
    }));
    jobsCache = { at: Date.now(), data: out };
    return json(out);
  }
  const detail = /^\/api\/jobs\/(\d+)$/.exec(path);
  if (detail && method === "GET") {
    const [r, j] = await Promise.all([gh(env, `runs/${detail[1]}`), gh(env, `runs/${detail[1]}/jobs`)]);
    const steps = j.jobs.flatMap((x) => x.steps || []).map((s) => ({ name: s.name, status: s.status, conclusion: s.conclusion, started: s.started_at, completed: s.completed_at }));
    return json({ id: r.id, name: r.display_title, run_number: r.run_number, status: r.status, conclusion: r.conclusion, url: r.html_url, at: r.created_at, started: r.run_started_at, ended: r.updated_at, steps });
  }
  const cancel = /^\/api\/jobs\/(\d+)\/cancel$/.exec(path);
  if (cancel && method === "POST") {
    await gh(env, `runs/${cancel[1]}/cancel`, {});
    return json({ ok: true });
  }
  if (path === "/api/movies" && method === "POST") {
    const type = body.type || "single";
    const title = String(body.title || "").trim().slice(0, 150);
    const name = String(body.name || "").trim().slice(0, 100);
    const links = (Array.isArray(body.links) ? body.links : [body.drive_url]).map((s) => String(s || "").trim()).filter(Boolean);
    if (!["single", "series", "album"].includes(type)) return json({ error: "Kiểu không hợp lệ" }, 400);
    if (!links.length || links.length > MAX_LINKS) return json({ error: `Cần từ 1 đến ${MAX_LINKS} link` }, 400);
    const seen = new Set(), unique = [];
    for (const link of links) {   // bỏ link trùng (cùng ID file Drive)
      let key = link;
      try { key = driveId(new URL(link)) || link; } catch { /* link hỏng báo lỗi ở vòng kiểm tra dưới */ }
      if (!seen.has(key)) { seen.add(key); unique.push(link); }
    }
    const skipped = links.length - unique.length;
    links.splice(0, links.length, ...unique);
    for (const link of links) {
      let url;
      try { url = new URL(link); } catch { return json({ error: `Link không hợp lệ: ${link.slice(0, 80)}` }, 400); }
      if (!["https:", "http:"].includes(url.protocol) || url.username || link.length > 4000)
        return json({ error: `Link không được hỗ trợ: ${url.hostname}` }, 400);
      if (/(^|\.)(mypikpak\.(com|net)|pikpak\.me)$/.test(url.hostname) && url.pathname.startsWith("/s/"))
        return json({ error: "Chưa hỗ trợ link chia sẻ PikPak, hãy dán link tải trực tiếp" }, 400);
      if (driveId(url) === "" && ["drive.google.com", "docs.google.com"].includes(url.hostname) && url.pathname.includes("/folders/")) return json({ error: "Dán link từng file, chưa hỗ trợ link thư mục" }, 400);
    }
    if (type !== "single" && !slug(name)) return json({ error: "Cần tên bộ hoặc album" }, 400);
    if (!CATS.includes(body.category) || !["720", "1080"].includes(body.max_height) || !["auto", "multi"].includes(body.mode))
      return json({ error: "Thiếu loại, chất lượng hoặc chế độ" }, 400);
    const season = num(body.season);
    const album = type === "single" ? "" : JSON.stringify({ type, name, ...(type === "series" && season ? { season } : {}) });
    const ids = [];
    for (const link of links) {   // gửi lần lượt để hàng đợi giữ đúng thứ tự dán
      // đuôi ngẫu nhiên: trùng tên không được đè phim cũ
      const video_id = `${slug(name || title) || "video"}-${crypto.randomUUID().slice(0, 6)}`;
      try {
        await run(env, { action: "add", source_url: link, video_id, title: links.length === 1 ? title : "", category: body.category, max_height: body.max_height, mode: body.mode, album });
      } catch (e) {
        return json({ error: `Mới gửi được ${ids.length}/${links.length} link. ${e.message}` }, 502);
      }
      ids.push(video_id);
    }
    return json({ ids, skipped });
  }
  if (path === "/api/repack" && method === "POST") {   // đóng gói lại phim cũ: mỗi site có phim một lần chạy
    const r = await fetch(`${env.HUB_URL}/catalog/sites.json?t=${Date.now()}`);
    if (!r.ok) throw new Error(`Không đọc được danh sách site: HTTP ${r.status}`);
    const sites = ((await r.json()).sites || []).filter((s) => s.movies > 0);
    if (!sites.length) return json({ error: "Chưa có phim nào" }, 400);
    for (const s of sites) await run(env, { action: "repack", site: String(s.site) });
    return json({ sites: sites.map((s) => s.site) });
  }
  if (path === "/api/group" && method === "POST") {
    const ids = Array.isArray(body.ids) ? body.ids : [];
    if (!ids.length || ids.length > 100 || !ids.every((i) => ID.test(i))) return json({ error: "Chọn từ 1 đến 100 video" }, 400);
    const album = { ids };
    if (body.type !== undefined) {
      if (!["series", "album", "none"].includes(body.type)) return json({ error: "Kiểu không hợp lệ" }, 400);
      album.type = body.type;
      if (body.type !== "none") {
        album.name = String(body.name || "").trim().slice(0, 100);
        if (!slug(album.name)) return json({ error: "Cần tên bộ hoặc album" }, 400);
      }
    }
    if (num(body.season)) album.season = num(body.season);
    if (num(body.episode)) album.episode = num(body.episode);
    if (body.cover) album.cover = true;
    await run(env, { action: "relabel", video_id: ids[0], album: JSON.stringify(album) });
    return json({ ok: true });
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

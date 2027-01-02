// Dashboard CDN Mini: giữ token GitHub ở đây, trình duyệt không bao giờ thấy.
import PAGE from "./app.html";

const COOKIE_TTL = 12 * 3600;
const CATS = ["long", "normal", "sensitive"];
const ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
const enc = new TextEncoder();
const MAX_LINKS = 30;
const MAX_EP_SUBS = 300;   // chỉ chặn payload bất thường (số file sub kèm một tập), KHÔNG phải giới hạn phụ đề: sub Việt/Anh ghép đúng không bị loại vì số lượng
const REENCODE = ["ask", "auto", "skip"];             // khi cắt nhanh không được: hỏi / tự mã hóa / bỏ qua
const DECIDE_STEP = "Cần quyết định";                 // tên bước trong pipeline.yml
const ROUTE_STEP = "Smart route";                    // tên bước trong pipeline.yml
const ROUTE_MARK = "VCDN_SMARTROUTE";                 // tiền tố dòng log do scripts/smartroute.py in ra
const routeCache = new Map();                         // run đã xong thì không đổi nữa
const DECIDE_MARK = "VCDN_DECISION";                  // tiền tố dòng log do scripts/stash.py in ra
const DECIDE_DAYS = 3;                                // file nguồn đã lưu bị dọn sau 3 ngày
const MAGNET = /^magnet:\?xt=urn:btih:([A-Fa-f0-9]{40}|[A-Za-z2-7]{32})(&\S*)?$/;
const firstLink = (s) => { const g = /magnet:\?\S+/i.exec(s); if (g) return g[0]; const m = /https?:\/\/\S+/.exec(s); return m ? m[0].replace(/[.,;)]+$/, "") : s; };   // giống fetch.py: link http(s) đầu tiên, bỏ .,;) ở cuối
const tagOf = (name) => (/\s\[([a-z0-9][a-z0-9-]*)\]$/.exec(name || "") || [])[1] || "";   // run-name dạng "add: tên [video_id]"
const decisionCache = new Map();                      // run đã xong thì kết quả không đổi nữa
// ID file Drive: link ?usp=sharing, ?usp=drive_link hay open?id= của cùng một file vẫn là một
const driveId = (u) => ["drive.google.com", "docs.google.com"].includes(u.hostname)
  ? (/\/d\/([\w-]{10,})/.exec(u.pathname) || [])[1] || u.searchParams.get("id") || "" : "";
let jobsCache = { at: 0, data: null };   // nhớ tạm danh sách job: mỗi lần hỏi chi tiết là một request GitHub (hạn mức 5.000/giờ)
const PK_ID = /^[a-z0-9][a-z0-9-]{0,31}$/;
const PK_MAX = 20;
const pkMask = (t) => (t.length > 12 ? `${t.slice(0, 4)}…${t.slice(-4)}` : "••••");
async function pkLoad(env) {   // tất cả tài khoản nằm trong một khóa KV: mỗi lần làm mới dashboard chỉ tốn một lượt đọc
  if (!env.PIKPAK) throw new Error("Chưa gắn KV PIKPAK. Thêm quyền Workers KV Storage: Edit cho API token Cloudflare rồi chạy lại workflow Deploy dashboard");
  try { return JSON.parse((await env.PIKPAK.get("accounts")) || "{}"); } catch { return {}; }
}
// ---- phụ đề: file sub gửi từ dashboard nằm tạm ở KV (7 ngày), job GitHub lấy về bằng mật khẩu dashboard
const SUB_KEY = /^[a-f0-9]{32}$/;
const TORRENT = /^torrent:[a-f0-9]{32}$/;   // file .torrent gửi từ dashboard, nằm tạm ở KV 7 ngày
const SUB_DIR = /^subtitles\/[A-Za-z0-9_-]{1,40}$/;
const SUB_LANG = /^[a-zA-Z]{2,3}(-[A-Za-z0-9]{2,8})?$/;
const SUB_EXT = /\.(srt|vtt|ass|ssa)$/i;
const SUB_MAX_B64 = 2_800_000;   // .torrent: ~2 MB sau khi giải mã base64
const SUBFILE_MAX_B64 = 6_800_000;   // file sub (.ass có thể nặng): ~5 MB sau khi giải mã base64
const subName = (v) => String(v || "").replace(/["\r\n\\]/g, " ").trim().slice(0, 60);
const SUB_DEFAULT_NAME = { vi: "Tiếng Việt", en: "Tiếng Anh" };   // không đặt tên: lấy theo ngôn ngữ, giống subedit.py
const subTitle = (v, lang) => { const n = subName(v); return n && n !== "Phụ đề" ? n : SUB_DEFAULT_NAME[lang.toLowerCase().split("-")[0]] || "Phụ đề"; };
function subOps(o) {   // kiểm tra và chuẩn hóa; giống check_ops trong scripts/subedit.py
  if (!o || typeof o !== "object") throw new Error("Thiếu thông tin sub");
  const out = {};
  if (o.remove !== undefined) {
    if (o.remove === "all") out.remove = "all";
    else if (Array.isArray(o.remove) && o.remove.length <= 30 && o.remove.every((d) => typeof d === "string" && SUB_DIR.test(d))) out.remove = [...new Set(o.remove)].sort();
    else throw new Error("Danh sách sub cần xóa không hợp lệ");
  }
  if (o.add !== undefined) {
    if (!Array.isArray(o.add) || o.add.length > 5) throw new Error("Tối đa 5 sub mới một lần");
    out.add = o.add.map((a) => {
      if (!a || !SUB_KEY.test(String(a.key))) throw new Error("File sub chưa được tải lên");
      const off = a.offset === undefined || a.offset === "" ? 0 : +a.offset;
      if (!Number.isFinite(off) || Math.abs(off) > 600) throw new Error("Lệch giờ phải trong khoảng ±600 giây");
      const lang = String(a.lang || "");
      return { key: a.key, name: subTitle(a.name, lang), lang: SUB_LANG.test(lang) ? lang.toLowerCase() : "", offset: Math.round(off * 1000) / 1000, default: !!a.default };
    });
  }
  if (!(out.remove && out.remove.length) && !(out.add && out.add.length)) throw new Error("Chưa có thay đổi nào");
  return out;
}
async function subFileOk(env, ops) {   // file sub phải còn trong KV (hết hạn sau 7 ngày)
  if (!env.PIKPAK) throw new Error("Chưa gắn KV PIKPAK. Thêm quyền Workers KV Storage: Edit cho API token Cloudflare rồi chạy lại workflow Deploy dashboard");
  for (const a of ops.add || []) if (!(await env.PIKPAK.get("subfile:" + a.key))) throw new Error("File sub đã hết hạn hoặc chưa tải lên, hãy chọn lại file");
}
// ---- bản dịch chờ duyệt: draft:<mã video> = lời gốc + bản dịch; draftreq:<mã> = ghi chú, sub cũ cần xóa, tự gắn
const DRAFT_TTL = 7 * 86400;
const srtTime = (t) => { const ms = Math.max(0, Math.round(t * 1000)); const p = (n, w = 2) => String(n).padStart(w, "0"); return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)},${p(ms % 1000, 3)}`; };
const wrapLine = (s) => s.split(" ").reduce((l, w) => { const last = l[l.length - 1]; if (last && (last + " " + w).length <= 42) l[l.length - 1] = last + " " + w; else l.push(w); return l; }, []).join("\n");
const wrap = (s) => s.split("\n").map((l) => l.trim()).filter(Boolean).map(wrapLine).join("\n");   // giữ dòng riêng của từng người
export const draftSrt = (rows) => rows.map(([a, b, , vi], i) => `${i + 1}\n${srtTime(a)} --> ${srtTime(b)}\n${wrap(String(vi))}\n`).join("\n");
export const b64utf8 = (s) => { let out = ""; for (const c of new TextEncoder().encode(s)) out += String.fromCharCode(c); return btoa(out); };
async function draftApi(req, env, path, body) {
  if (!env.PIKPAK) return json({ error: "Chưa gắn KV PIKPAK" }, 503);
  const id = req.method === "GET" ? new URL(req.url).searchParams.get("id") || "" : String(body.id || "");
  if (path === "/api/drafts" && req.method === "GET") {
    const { keys } = await env.PIKPAK.list({ prefix: "draft:" });
    return json({ drafts: keys.map((k) => ({ id: k.name.slice(6), ...(k.metadata || {}) })) });
  }
  if (!ID.test(id)) return json({ error: "Mã phim không hợp lệ" }, 400);
  if (path === "/api/draftreq" && req.method === "GET") return json(JSON.parse((await env.PIKPAK.get("draftreq:" + id)) || "{}"));
  if (path === "/api/draft" && req.method === "GET") return json({ draft: JSON.parse((await env.PIKPAK.get("draft:" + id)) || "null") });
  if (req.method !== "POST") return json({ error: "Không hỗ trợ" }, 405);
  if (path === "/api/draft") {
    const rows = body.rows;
    if (!Array.isArray(rows) || !rows.length || rows.length > 8000 || !rows.every((r) => Array.isArray(r) && Number.isFinite(r[0]) && Number.isFinite(r[1]))) return json({ error: "Bản nháp không hợp lệ" }, 400);
    const meta = { count: rows.length, language: String(body.language || "und").slice(0, 8), model: String(body.model || "").slice(0, 40), round: body.raw ? 0 : +body.round || 1, raw: !!body.raw, failed: +body.failed || 0, used: String(body.used || "").slice(0, 200), at: new Date().toISOString() };
    await env.PIKPAK.put("draft:" + id, JSON.stringify({ ...meta, rows }), { expirationTtl: DRAFT_TTL, metadata: meta });
    return json({ ok: true });
  }
  if (path === "/api/draft/discard") { await env.PIKPAK.delete("draft:" + id); return json({ ok: true }); }
  if (path !== "/api/draft/apply") return json({ error: "Không hỗ trợ" }, 404);
  const draft = JSON.parse((await env.PIKPAK.get("draft:" + id)) || "null");
  if (!draft) return json({ error: "Bản dịch không còn (đã gắn, đã bỏ hoặc quá 7 ngày)" }, 404);
  if (draft.raw) return json({ error: "Đây là sub gốc chưa dịch: tải về tự dịch rồi thêm bằng mục Thêm sub mới" }, 400);
  const v = (await fullVideos(env))[id];
  if (!v || !v.master || !Number.isInteger(+v.site)) return json({ error: "Không tìm thấy phim" }, 404);
  const have = (await masterSubs(env, v)).map((x) => x.dir);
  const remove = Array.isArray(body.remove) ? body.remove.filter((d) => have.includes(d)) : [];
  const drop = new Set(Array.isArray(body.drop) ? body.drop : []);   // câu người duyệt chọn bỏ (số thứ tự)
  const rows = draft.rows.filter((_, i) => !drop.has(i));
  if (!rows.length) return json({ error: "Đã bỏ hết câu, không còn gì để gắn" }, 400);
  const key = crypto.randomUUID().replace(/-/g, "");
  await env.PIKPAK.put("subfile:" + key, JSON.stringify({ name: "autosub.srt", data: b64utf8(draftSrt(rows)) }), { expirationTtl: DRAFT_TTL });
  const tag = [draft.model, draft.round > 1 ? `lần ${draft.round}` : ""].filter(Boolean).join(", ");
  const ops = subOps({ ...(remove.length ? { remove } : {}), add: [{ key, lang: "vi", name: "Tiếng Việt" + (tag ? ` (${tag})` : ""), default: true }] });
  await run(env, { action: "repack", sub_ops: JSON.stringify(ops), site: String(v.site), video_id: id });
  await env.PIKPAK.delete("draft:" + id);
  return json({ ok: true });
}
async function masterSubs(env, v) {   // đọc master công khai của phim: danh sách sub hiện có
  const m = await fetch(v.master);
  if (!m.ok) throw new Error(`Không đọc được master: HTTP ${m.status}`);
  const text = await m.text();
  const attr = (l, k) => { const r = new RegExp(`(?<![-A-Z])${k}=("[^"]*"|[^,]*)`).exec(l); return r ? r[1].replace(/^"|"$/g, "") : ""; };
  return text.split(/\r?\n/).filter((l) => l.startsWith("#EXT-X-MEDIA:") && l.includes("TYPE=SUBTITLES"))
    .map((l) => ({ dir: attr(l, "URI").replace(/\/[^/]*$/, ""), name: attr(l, "NAME"), lang: attr(l, "LANGUAGE"), default: attr(l, "DEFAULT") === "YES" }));
}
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
async function ghRepo(env, path, body, raw) {
  const r = await fetch(`${env.GH_API || "https://api.github.com"}/repos/${env.GH_REPO}/${path}`, {
    method: body ? "POST" : "GET",
    headers: { authorization: `Bearer ${env.GH_TOKEN}`, accept: "application/vnd.github+json", "user-agent": "vcdn-dash" },
    body: body && JSON.stringify(body),
  });
  const text = await r.text();
  if (!r.ok) throw new Error(`GitHub ${r.status}: ${text.slice(0, 200)}`);
  if (raw) return text;
  return text ? JSON.parse(text) : {};
}
const gh = (env, path, body) => ghRepo(env, `actions/${path}`, body);
const autosubRuns = async (env) => (await gh(env, "workflows/autosub.yml/runs?per_page=20")).workflow_runs || [];
const run = (env, inputs) => gh(env, "workflows/pipeline.yml/dispatches", { ref: env.GH_REF || "main", inputs });
const slug = (s) => s.toLowerCase().replace(/đ/g, "d").normalize("NFD").replace(/[̀-ͯ]/g, "")
  .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 55).replace(/-$/, "");

// Thẻ "Cần quyết định": job dừng thành công, có bước DECIDE_STEP; lý do nằm ở một dòng log của job (đọc bằng quyền Actions: Read).
// Mọi thứ đọc về từ log đều được kiểm tra lại trước khi dùng.
async function readDecision(env, jobId) {
  const log = await ghRepo(env, `actions/jobs/${jobId}/logs`, undefined, true);
  const hits = [...log.matchAll(new RegExp(`${DECIDE_MARK} (\\{.*\\})\\s*$`, "gm"))];
  if (!hits.length) throw new Error("Không đọc được lý do dừng từ log của job");
  let p;
  try { p = JSON.parse(hits.at(-1)[1]); } catch { throw new Error("Lý do dừng không đọc được"); }
  const id = String(p.id || "");
  const src = String(p.src || "");
  if (!ID.test(id)) throw new Error("Mã video trong thẻ không hợp lệ");
  const num0 = (v) => (Number.isFinite(+v) && +v > 0 ? +v : null);
  return {
    id, src,
    keep: p.keep === true && (src === `${id}.mp4` || src === `${id}.part001`),   // tên file phải đúng quy ước lưu nguồn
    est_min: num0(p.est_min), codec: String(p.codec || "").slice(0, 20), w: num0(p.w), h: num0(p.h), dur: num0(p.dur), bytes: num0(p.bytes),
    reasons: (Array.isArray(p.reasons) ? p.reasons : []).slice(0, 5).map((r) => ({ code: String(r.code || "other").slice(0, 20), detail: String(r.detail || "").slice(0, 200) })),
    title: String(p.title || "").slice(0, 150),
    category: CATS.includes(p.category) ? p.category : "auto",
    album: String(p.album || "").slice(0, 600),
    no_subs: p.no_subs === true,
    sub_ops: (() => { try { return p.sub_ops ? JSON.stringify(subOps(JSON.parse(p.sub_ops))) : ""; } catch { return ""; } })(),   // đọc từ log: kiểm tra lại
  };
}
async function decisionOf(env, r) {
  if (decisionCache.has(r.id)) return decisionCache.get(r.id);
  const jobs = (await gh(env, `runs/${r.id}/jobs`)).jobs || [];
  const hit = jobs.find((j) => (j.steps || []).some((s) => s.name === DECIDE_STEP && s.conclusion === "success"));
  let d = null;
  if (hit) {
    try { d = await readDecision(env, hit.id); }
    catch (e) {   // lỗi không nhớ tạm: thêm quyền xong là đọc lại được ngay
      return { error: /\b(403|404|410)\b/.test(e.message) ? "Không đọc được log của job (token dashboard cần quyền Actions: Read, hoặc log đã hết hạn)" : e.message };
    }
  }
  if (decisionCache.size > 300) decisionCache.clear();
  decisionCache.set(r.id, d);
  return d;
}
// Smart route: mỗi job encode (một phim) đã xong có một dòng log; đọc về, kiểm tra lại từng trường trước khi gửi cho trình duyệt.
async function routesOf(env, r) {
  if (routeCache.has(r.id)) return routeCache.get(r.id);
  const jobs = ((await gh(env, `runs/${r.id}/jobs`)).jobs || [])
    .filter((j) => j.status === "completed" && (j.steps || []).some((s) => s.name === ROUTE_STEP && s.conclusion === "success")).slice(0, 10);
  const out = [];
  for (const j of jobs) {
    try {
      const log = await ghRepo(env, `actions/jobs/${j.id}/logs`, undefined, true);
      const hit = [...log.matchAll(new RegExp(`${ROUTE_MARK} (\\{.*\\})\\s*$`, "gm"))].at(-1);
      if (!hit) continue;
      const p = JSON.parse(hit[1]);
      if (!["copy", "flash", "single", "slice"].includes(p.route)) continue;
      const n = (v) => (Number.isFinite(+v) && +v >= 0 ? +v : null);
      out.push({ id: String(p.id || "").slice(0, 64), route: p.route, codec: String(p.codec || "").slice(0, 20), w: n(p.w), h: n(p.h),
        dur: n(p.dur), mbps: n(p.mbps), min: n(p.min), gb: n(p.gb), why: String(p.why || "").slice(0, 300) });
    } catch { /* thiếu quyền đọc log hoặc log hết hạn: bỏ qua, không làm hỏng danh sách job */ }
  }
  if (r.status === "completed") { if (routeCache.size > 300) routeCache.clear(); routeCache.set(r.id, out); }
  return out;
}
const supersededBy = (runs, r, id) => runs.some((o) => o.id !== r.id && o.created_at > r.created_at && tagOf(o.display_title) === id);
const publicDecision = (d) => d && (d.error ? { error: d.error } : { id: d.id, keep: d.keep, est_min: d.est_min, codec: d.codec, w: d.w, h: d.h, dur: d.dur, bytes: d.bytes, reasons: d.reasons });

// ---- sổ đăng ký đợt (D1). Khóa (batch_id, file_id) nên gửi lại cùng một báo cáo không tạo bản ghi trùng.
const STATUSES = ["pending", "encoding", "ready", "failed", "deploying", "deployed"];
const FIELDS = ["video_id", "output_ref", "size_bytes", "error"];
async function registry(env, body) {
  if (!env.DB) return json({ error: "Chưa gắn D1 (binding DB)" }, 503);
  await env.DB.prepare(`CREATE TABLE IF NOT EXISTS files (batch_id TEXT, file_id TEXT, source TEXT, status TEXT, video_id TEXT,
    output_ref TEXT, size_bytes INTEGER, error TEXT, started_at TEXT, completed_at TEXT, deployed_at TEXT, PRIMARY KEY (batch_id, file_id))`).run();
  const batch = String(body.batch_id || "");
  if (!/^\d{1,20}$/.test(batch)) return json({ error: "batch_id không hợp lệ" }, 400);
  const now = new Date().toISOString();
  if (body.op === "create") {
    const files = Array.isArray(body.files) ? body.files.slice(0, 40) : [];
    if (!files.length) return json({ error: "Manifest rỗng" }, 400);
    await env.DB.batch(files.map((f) => env.DB.prepare("INSERT OR IGNORE INTO files (batch_id, file_id, source, status) VALUES (?, ?, ?, 'pending')")
      .bind(batch, String(f.file_id), String(f.source || "").slice(0, 200))));
  } else if (body.op === "update") {
    const items = Array.isArray(body.items) ? body.items.slice(0, 40) : [];
    if (!items.every((i) => STATUSES.includes(i.status))) return json({ error: "Trạng thái không hợp lệ" }, 400);
    const at = { encoding: "started_at", ready: "completed_at", failed: "completed_at", deployed: "deployed_at" };
    if (items.length) await env.DB.batch(items.map((i) => {
      const keys = FIELDS.filter((k) => i[k] !== undefined);
      const set = ["status = ?", ...keys.map((k) => `${k} = ?`), ...(at[i.status] ? [`${at[i.status]} = ?`] : []), ...(i.status === "encoding" ? ["error = NULL"] : [])];
      return env.DB.prepare(`UPDATE files SET ${set.join(", ")} WHERE batch_id = ? AND file_id = ?`)
        .bind(i.status, ...keys.map((k) => i[k]), ...(at[i.status] ? [now] : []), batch, String(i.file_id));
    }));
  } else if (body.op !== "get") return json({ error: "Lệnh không hợp lệ" }, 400);
  const { results } = await env.DB.prepare("SELECT * FROM files WHERE batch_id = ? ORDER BY CAST(file_id AS INTEGER)").bind(batch).all();
  const counts = Object.fromEntries(STATUSES.map((s) => [s, results.filter((r) => r.status === s).length]));
  return json({ batch_id: batch, expected_count: results.length, counts, files: results });
}

// ---- điều phối D1: theo dõi phim chờ đăng, nhận lô nguyên tử, khóa đăng theo từng site, tự đăng phần dư của đợt.
// Mọi thao tác ghi lặp lại vẫn an toàn. Gói phim vẫn nằm ở release GitHub; D1 chỉ giữ thông tin.
const COORD_STATUS = ["ready", "claimed", "deployed"];
const MAX_RELEASE_TRIES = 6;   // một đợt tự đăng phần dư tối đa bấy nhiêu lần
async function coordInit(env) {
  await env.DB.batch([
    env.DB.prepare(`CREATE TABLE IF NOT EXISTS films (video_id TEXT, ver TEXT, batch_id TEXT, site INTEGER, size_bytes INTEGER,
      new_bytes INTEGER, new_files INTEGER, status TEXT, claimed_by TEXT, claim_until INTEGER, updated_at TEXT, PRIMARY KEY (video_id, ver))`),
    env.DB.prepare("CREATE TABLE IF NOT EXISTS site_locks (site INTEGER PRIMARY KEY, owner TEXT, until INTEGER)"),
    env.DB.prepare("CREATE TABLE IF NOT EXISTS batch_ctl (batch_id TEXT PRIMARY KEY, tries INTEGER, updated_at TEXT)"),
  ]);
}
const int = (v) => (Number.isFinite(+v) && +v >= 0 ? Math.floor(+v) : 0);
const VID = /^[a-z0-9][a-z0-9-]{0,63}$/;
const VER = /^\d+-\d+$/;
const OWNER = /^[\w.-]{1,80}$/;
async function coord(env, body) {
  if (!env.DB) return json({ error: "Chưa gắn D1 (binding DB)" }, 503);
  await coordInit(env);
  const now = Date.now(), iso = new Date(now).toISOString(), owner = String(body.owner || "");
  const needOwner = () => (OWNER.test(owner) ? null : json({ error: "owner không hợp lệ" }, 400));
  const items = (Array.isArray(body.items) ? body.items : []).slice(0, 100)
    .filter((i) => VID.test(String(i.id)) && VER.test(String(i.ver)));
  const ttl = Math.min(Math.max(int(body.ttl) || 5400, 60), 4 * 3600) * 1000;
  switch (body.op) {
    case "ready": {   // job mã hóa đã đẩy đủ gói lên kho tạm
      if (!items.length) return json({ error: "Thiếu phim" }, 400);
      await env.DB.batch(items.map((i) => env.DB.prepare(
        `INSERT INTO films (video_id, ver, batch_id, size_bytes, new_bytes, new_files, status, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?)
         ON CONFLICT(video_id, ver) DO UPDATE SET batch_id = excluded.batch_id, size_bytes = excluded.size_bytes, new_bytes = excluded.new_bytes,
           new_files = excluded.new_files, updated_at = excluded.updated_at WHERE films.status != 'deployed'`)
        .bind(i.id, i.ver, String(i.batch || ""), int(i.size), int(i.new), int(i.new_files), iso)));
      return json({ ok: true });
    }
    case "claim": {   // nhận phim nguyên tử: chỉ phim còn 'ready' (hoặc của chính owner, hoặc claim đã hết hạn) mới được cấp
      const bad = needOwner(); if (bad) return bad;
      await env.DB.batch(items.flatMap((i) => [
        env.DB.prepare(`INSERT OR IGNORE INTO films (video_id, ver, batch_id, size_bytes, new_bytes, new_files, status, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?)`)
          .bind(i.id, i.ver, String(i.batch || ""), int(i.size), int(i.new), int(i.new_files), iso),
        env.DB.prepare(`UPDATE films SET status = 'claimed', claimed_by = ?, claim_until = ?, updated_at = ?
          WHERE video_id = ? AND ver = ? AND (status = 'ready' OR (status = 'claimed' AND (claimed_by = ? OR claim_until < ?)))`)
          .bind(owner, now + ttl, iso, i.id, i.ver, owner, now),
      ]));
      const { results } = await env.DB.prepare("SELECT video_id, ver FROM films WHERE status = 'claimed' AND claimed_by = ?").bind(owner).all();
      const mine = new Set(results.map((r) => `${r.video_id}.${r.ver}`));
      return json({ granted: items.filter((i) => mine.has(`${i.id}.${i.ver}`)).map((i) => ({ id: i.id, ver: i.ver })) });
    }
    case "unclaim": {   // nhả phim của owner về hàng chờ (deploy lỗi, hoặc chọn lại lô)
      const bad = needOwner(); if (bad) return bad;
      await env.DB.prepare("UPDATE films SET status = 'ready', claimed_by = NULL, claim_until = NULL, updated_at = ? WHERE status = 'claimed' AND claimed_by = ?")
        .bind(iso, owner).run();
      return json({ ok: true });
    }
    case "done": {   // đã đăng xong
      const bad = needOwner(); if (bad) return bad;
      const site = int(body.site);
      await env.DB.batch(items.map((i) => env.DB.prepare(
        "UPDATE films SET status = 'deployed', site = ?, claimed_by = NULL, claim_until = NULL, updated_at = ? WHERE video_id = ? AND ver = ?")
        .bind(site, iso, i.id, i.ver)));
      return json({ ok: true });
    }
    case "lock": {   // khóa đăng của một site; cùng owner gọi lại là gia hạn
      const bad = needOwner(); if (bad) return bad;
      const site = int(body.site);
      if (!site) return json({ error: "site không hợp lệ" }, 400);
      await env.DB.prepare("INSERT OR IGNORE INTO site_locks (site, owner, until) VALUES (?, NULL, 0)").bind(site).run();
      await env.DB.prepare("UPDATE site_locks SET owner = ?, until = ? WHERE site = ? AND (owner = ? OR owner IS NULL OR until < ?)")
        .bind(owner, now + ttl, site, owner, now).run();
      const row = await env.DB.prepare("SELECT owner, until FROM site_locks WHERE site = ?").bind(site).first();
      return json({ granted: row.owner === owner, holder: row.owner, until: row.until });
    }
    case "locks": {   // các site đang bị khóa bởi lần deploy KHÁC (không tính khóa của chính owner): runner dùng để né site bận
      const { results } = await env.DB.prepare("SELECT site, owner FROM site_locks WHERE owner IS NOT NULL AND until > ?").bind(now).all();
      return json({ locks: results.filter((r) => r.owner !== owner).map((r) => ({ site: r.site })) });
    }
    case "unlock": {
      const bad = needOwner(); if (bad) return bad;
      await env.DB.prepare("UPDATE site_locks SET owner = NULL, until = 0 WHERE site = ? AND owner = ?").bind(int(body.site), owner).run();
      return json({ ok: true });
    }
    case "leftover": {   // đợt còn phim chưa đăng: tự chạy action=release, tối đa MAX_RELEASE_TRIES lần
      const batch = String(body.batch_id || "");
      if (!/^\d{1,20}$/.test(batch)) return json({ error: "batch_id không hợp lệ" }, 400);
      if (!body.progress) return json({ dispatched: false, reason: "lượt này không đăng được phim nào, dừng để khỏi lặp" });
      await env.DB.prepare("INSERT OR IGNORE INTO batch_ctl (batch_id, tries, updated_at) VALUES (?, 0, ?)").bind(batch, iso).run();
      const upd = await env.DB.prepare("UPDATE batch_ctl SET tries = tries + 1, updated_at = ? WHERE batch_id = ? AND tries < ?")
        .bind(iso, batch, MAX_RELEASE_TRIES).run();
      if (!upd.meta?.changes) return json({ dispatched: false, reason: `đã tự đăng ${MAX_RELEASE_TRIES} lần, dừng` });
      await run(env, { action: "release", batch_id: batch });
      return json({ dispatched: true });
    }
    default:
      return json({ error: "Lệnh không hợp lệ" }, 400);
  }
}
async function coordStatus(env) {
  if (!env.DB) return json({ films: [], locks: [], error: "Chưa gắn D1 (binding DB)" });
  await coordInit(env);
  const now = Date.now();
  const [films, locks] = await Promise.all([
    env.DB.prepare("SELECT * FROM films WHERE status != 'deployed' OR updated_at > ? ORDER BY updated_at DESC LIMIT 200")
      .bind(new Date(now - 7 * 864e5).toISOString()).all(),
    env.DB.prepare("SELECT site, owner, until FROM site_locks WHERE owner IS NOT NULL AND until > ?").bind(now).all(),
  ]);
  const counts = Object.fromEntries(COORD_STATUS.map((s) => [s, films.results.filter((f) => f.status === s).length]));
  return json({ counts, films: films.results, locks: locks.results });
}

const SCAN_ID = /^[a-f0-9]{8}$/;
const SCAN_MAX = 40;   // số magnet tối đa một lần quét (khớp scripts/magnet_scan.py)
const SCAN_TTL = 7 * 86400;
const runnerOk = async (req, env) => {   // runner GitHub xác thực bằng mật khẩu dashboard; sai thì trả Response lỗi
  const key = (/^Bearer (.+)$/.exec(req.headers.get("authorization") || "") || [])[1] || "";
  if ((await sign(env, "p" + key)) === (await sign(env, "p" + env.ADMIN_PASSWORD))) return null;
  if (env.LIMITER && !(await env.LIMITER.limit({ key: "r" + (req.headers.get("cf-connecting-ip") || "?") })).success) return json({ error: "Thử quá nhiều lần" }, 429);
  return json({ error: "Sai khóa" }, 401);
};
// Runner gửi kết quả từng magnet: file .torrent nằm ở KV torrent:<khóa> (job tải tập dùng lại), tóm tắt ở mscan:<mã>:<số thứ tự>
async function scanStore(env, b) {
  if (!env.PIKPAK) return json({ error: "Chưa gắn KV PIKPAK" }, 503);
  const req = String(b.req || ""), n = Number(b.n);
  if (!SCAN_ID.test(req) || !Number.isInteger(n) || n < 0 || n >= SCAN_MAX) return json({ error: "Dữ liệu không hợp lệ" }, 400);
  if (!(await env.PIKPAK.get("mscan:" + req))) return json({ error: "Không có yêu cầu quét này" }, 404);
  let item;
  if (b.ok === true) {
    const data = String(b.torrent || "");
    let first = "";
    try { first = atob(data).slice(0, 1); } catch { /* báo lỗi ở dưới */ }
    if (first !== "d" || data.length > SUB_MAX_B64) item = { ok: false, error: "File .torrent không hợp lệ hoặc quá lớn" };
    else {
      const key = crypto.randomUUID().replace(/-/g, "");
      await env.PIKPAK.put("torrent:" + key, data, { expirationTtl: SCAN_TTL });
      const files = (Array.isArray(b.files) ? b.files : []).slice(0, 300)
        .map((f) => ({ i: Number(f.i) | 0, path: String(f.path || "").slice(0, 200), size: Number(f.size) || 0, video: f.video === true }));
      item = { ok: true, name: String(b.name || "").slice(0, 200), total: Number(b.total) || 0, count: Number(b.count) || files.length, files, src: "torrent:" + key };
    }
  } else item = { ok: false, error: String(b.error || "Không lấy được metadata").slice(0, 200) };
  await env.PIKPAK.put(`mscan:${req}:${n}`, JSON.stringify(item), { expirationTtl: SCAN_TTL });
  return json({ ok: true });
}

// ---- Phim loại "sensitive" (nhãn 0001): KHÔNG nằm trong catalog công khai, chỉ ở KV của Worker ----
// KV: sens:catalog = {videos}, sth:<id> = ảnh bìa (JPEG). Hai nơi xem: dashboard (cookie đăng nhập) và trang công khai (token 2 giờ).
const SENS_KEY = "sens:catalog", SENS_TTL_MS = 2 * 36e5, SENS_BODY_MAX = 20e6, THUMB_MAX = 2e6;
async function sensLoad(env) {
  const raw = env.PIKPAK ? await env.PIKPAK.get(SENS_KEY) : null;
  try { return raw ? JSON.parse(raw).videos || {} : {}; } catch { return {}; }
}
async function pubVideos(env) {
  const r = await fetch(`${env.HUB_URL}/catalog/index.json?t=${Date.now()}`);
  if (r.status === 404) return {};
  if (!r.ok) throw new Error(`Không đọc được catalog: HTTP ${r.status}`);
  return (await r.json()).videos || {};
}
// danh sách đầy đủ cho dashboard (đã đăng nhập): catalog công khai + phim sensitive (bản sensitive thắng khi trùng ID)
async function fullVideos(env) {
  const [pub, sens] = await Promise.all([pubVideos(env), sensLoad(env)]);
  for (const [id, v] of Object.entries(sens)) pub[id] = { ...v, category: "sensitive", ...(v.sthumb ? { thumb: `/api/sthumb/${id}` } : {}) };
  return pub;
}
async function sthumbGet(env, id, extra = {}) {
  const buf = env.PIKPAK ? await env.PIKPAK.get("sth:" + id, "arrayBuffer") : null;
  return buf ? new Response(buf, { headers: { "content-type": "image/jpeg", "cache-control": "private, max-age=3600", ...extra } }) : json({ error: "Không có ảnh" }, 404, extra);
}
// Runner gửi danh sách phim sensitive sau mỗi lần dựng trang chính; trả về ảnh nào còn thiếu để runner gửi tiếp
async function sensStore(env, b) {
  if (!env.PIKPAK) return json({ error: "Chưa gắn KV PIKPAK" }, 503);
  const vids = b && b.videos && typeof b.videos === "object" && !Array.isArray(b.videos) ? b.videos : null;
  if (!vids || !Object.keys(vids).every((id) => ID.test(id))) return json({ error: "Dữ liệu không hợp lệ" }, 400);
  const body = JSON.stringify({ videos: vids, at: new Date().toISOString() });
  if (body.length > SENS_BODY_MAX) return json({ error: "Danh sách quá lớn" }, 400);
  await env.PIKPAK.put(SENS_KEY, body);
  const have = new Set();
  let cursor;
  do {
    const l = await env.PIKPAK.list({ prefix: "sth:", cursor });
    for (const k of l.keys) have.add(k.name.slice(4));
    cursor = l.list_complete ? undefined : l.cursor;
  } while (cursor);
  for (const id of have) if (!(vids[id] && vids[id].sthumb)) { await env.PIKPAK.delete("sth:" + id); have.delete(id); }
  const fresh = new Set(Array.isArray(b.fresh) ? b.fresh.map(String) : []);
  const need = Object.keys(vids).filter((id) => vids[id].sthumb && (!have.has(id) || fresh.has(id)));
  return json({ ok: true, count: Object.keys(vids).length, need });
}
const corsFor = (req, env) => {
  const o = req.headers.get("origin");
  return o && env.HUB_URL && o === env.HUB_URL
    ? { "access-control-allow-origin": o, "access-control-allow-headers": "authorization, content-type", "access-control-allow-methods": "GET, POST, OPTIONS", "access-control-max-age": "600", vary: "origin" }
    : { vary: "origin" };
};
const sensTokenOk = async (req, env) => {
  const m = /^Bearer (\d+)\.(.+)$/.exec(req.headers.get("authorization") || "");
  return !!m && +m[1] > Date.now() && m[2] === (await sign(env, "s" + m[1]));
};
// Trang công khai (khác tên miền, không dùng cookie): đăng nhập bằng cùng mật khẩu dashboard, nhận token 2 giờ
async function sensPublic(req, env, path) {
  const cors = corsFor(req, env), method = req.method;
  if (method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
  if (!cors["access-control-allow-origin"]) return json({ error: "Sai nguồn" }, 403, cors);
  const lim = async (k) => !env.LIMITER || (await env.LIMITER.limit({ key: k + (req.headers.get("cf-connecting-ip") || "?") })).success;
  if (path === "/api/s/login" && method === "POST") {
    if (!(await lim("s"))) return json({ error: "Thử quá nhiều lần, chờ 1 phút" }, 429, cors);
    const body = await req.json().catch(() => ({}));
    if ((await sign(env, "p" + String(body.password))) !== (await sign(env, "p" + env.ADMIN_PASSWORD))) return json({ error: "Sai mật khẩu" }, 401, cors);
    const exp = String(Date.now() + SENS_TTL_MS);
    return json({ token: `${exp}.${await sign(env, "s" + exp)}`, exp: +exp }, 200, cors);
  }
  if (!(await sensTokenOk(req, env))) {
    if (!(await lim("t"))) return json({ error: "Thử quá nhiều lần" }, 429, cors);
    return json({ error: "Hết phiên, nhập lại mật khẩu" }, 401, cors);
  }
  if (path === "/api/s/catalog" && method === "GET") return json({ videos: await sensLoad(env) }, 200, cors);
  const th = /^\/api\/s\/thumb\/([^/]+)$/.exec(path);
  if (th && ID.test(th[1]) && method === "GET") return sthumbGet(env, th[1], cors);
  return json({ error: "Không tìm thấy" }, 404, cors);
}

// ---- Tab "Server app": phim được chọn để hiện trong app. Khóa là id bộ/album, phim lẻ là id video.
// Lưu ở KV (đổi là có ngay, không phải chạy job GitHub); app đọc qua /api/public/server.
const SRV_KEY = "server:list", SRV_MAX = 500, SRV_ID = /^[a-z0-9][a-z0-9-]{0,99}$/, TMDB_IMG = /^\/[A-Za-z0-9._-]{1,100}$/;
const srvText = (v, n) => String(v ?? "").replace(/\s+/g, " ").trim().slice(0, n);
async function srvLoad(env) {
  if (!env.PIKPAK) throw new Error("Chưa gắn KV PIKPAK. Thêm quyền Workers KV Storage: Edit cho API token Cloudflare rồi chạy lại workflow Deploy dashboard");
  const raw = await env.PIKPAK.get(SRV_KEY);
  if (!raw) return {};
  return JSON.parse(raw).items || {};   // dữ liệu hỏng thì báo lỗi, không coi là rỗng (kẻo lần lưu sau xóa mất danh sách)
}
const srvKeys = (videos) => new Set(Object.entries(videos).filter(([, v]) => v.category !== "sensitive").map(([id, v]) => v.group?.id || id));
function srvEntry(b) {
  const t = b.tmdb;
  let tmdb = null;
  if (t) {
    const id = Number(t.id);
    if (!Number.isSafeInteger(id) || id <= 0 || !["movie", "tv"].includes(t.type)) throw new Error("TMDB id hoặc loại không hợp lệ");
    tmdb = { id, type: t.type };
    if (t.type === "tv" && Number.isInteger(t.season) && t.season >= 0 && t.season <= 99) tmdb.season = t.season;
  }
  return {
    name: srvText(b.name, 150),
    tmdb,
    vi: tmdb ? srvText(b.vi, 200) : "",
    year: tmdb && /^\d{4}$/.test(b.year) ? b.year : "",
    genres: tmdb && Array.isArray(b.genres) ? b.genres.map((g) => srvText(g, 40)).filter(Boolean).slice(0, 8) : [],
    poster: tmdb && TMDB_IMG.test(b.poster || "") ? b.poster : "",
  };
}
async function srvSave(env, body) {
  const key = String(body.key || "");
  if (!SRV_ID.test(key)) return json({ error: "Mã phim không hợp lệ" }, 400);
  const items = await srvLoad(env);
  if (body.remove === true) delete items[key];
  else {
    if (!srvKeys(await pubVideos(env)).has(key)) return json({ error: "Phim này không có trong thư viện công khai (đã xóa, đổi nhóm, hoặc loại 0001)" }, 404);
    const old = items[key];
    if (body.top === true) {
      if (!old) return json({ error: "Phim chưa có trên Server" }, 404);
      old.at = Date.now();
    } else {
      if (!old && Object.keys(items).length >= SRV_MAX) return json({ error: `Tối đa ${SRV_MAX} phim` }, 400);
      let entry;
      try { entry = srvEntry(body); } catch (e) { return json({ error: e.message }, 400); }
      items[key] = { ...entry, at: old?.at || Date.now() };
    }
  }
  await env.PIKPAK.put(SRV_KEY, JSON.stringify({ items }));
  return json({ items });
}
// Công khai cho app: chỉ trả phim còn nằm trong catalog công khai, để tên phim đã chuyển sang 0001 không lộ ra.
async function srvPublic(env) {
  const [items, videos] = await Promise.all([srvLoad(env), pubVideos(env)]);
  const keys = srvKeys(videos);
  return json({ items: Object.fromEntries(Object.entries(items).filter(([k]) => keys.has(k))) });
}

// ---------------- Tải file từ điện thoại ----------------
// App chia video thành phần < 100 MB (giới hạn một lần gửi của Cloudflare Free); mỗi phần thành một asset
// <mã>.partNNN trong release 'source', pipeline ghép lại (scripts/stash.py). GH_TOKEN cần Contents: Read and write.
const UP_ID = /^(?=.{8,64}$)(?:[a-z0-9][a-z0-9-]*-[0-9a-f]{6}|x[0-9a-f]{20})$/;
const UP_PART_MAX = 95_000_000;

async function ghApi(env, method, url, extra = {}) {
  const r = await fetch(url.startsWith("http") ? url : `${env.GH_API || "https://api.github.com"}/repos/${env.GH_REPO}/${url}`, {
    method, ...extra,
    headers: { authorization: `Bearer ${env.GH_TOKEN}`, accept: "application/vnd.github+json", "user-agent": "vcdn-dash", ...extra.headers },
  });
  if (r.status === 429 || (r.status === 403 && (r.headers.get("retry-after") || r.headers.get("x-ratelimit-remaining") === "0")))
    throw new Error("GitHub đang giới hạn tốc độ, đợi ít phút");
  if (r.status === 403) throw new Error("GitHub từ chối: token của dashboard cần quyền Contents: Read and write");
  return r;
}
async function sourceRelease(env) {
  let r = await ghApi(env, "GET", "releases/tags/source");
  if (r.status === 404) r = await ghApi(env, "POST", "releases", { body: JSON.stringify({ tag_name: "source", name: "source", prerelease: true }) });
  if (!r.ok) throw new Error(`Không mở được release 'source': GitHub ${r.status}`);
  return r.json();
}
async function partsOf(env, release, id) {
  const out = [];
  for (let page = 1; page <= 20; page++) {
    const r = await ghApi(env, "GET", `releases/${release.id}/assets?per_page=100&page=${page}`);
    if (!r.ok) throw new Error(`Không đọc được release 'source': GitHub ${r.status}`);
    const list = await r.json();
    for (const a of list) {
      const m = /^(.+)\.part(\d{3})$/.exec(a.name);
      if (m && m[1] === id) out.push({ asset: a.id, n: +m[2], size: a.size, ok: a.state === "uploaded" });
    }
    if (list.length < 100) break;
  }
  return out;
}
const dropAsset = (env, asset) => ghApi(env, "DELETE", `releases/assets/${asset}`);

// Sổ các file đã tạo job (D1): app mất câu trả lời rồi gửi lại thì không tạo job thứ hai, không phải up lại.
// sent = 0: đang gửi lệnh; quá 2 phút mà vẫn 0 thì coi như lần đó chết giữa chừng, cho gửi lại.
const UP_CLAIM_MS = 120_000;
async function upLedger(env) {
  await env.DB.prepare("CREATE TABLE IF NOT EXISTS uploads (id TEXT PRIMARY KEY, sent INTEGER, at INTEGER)").run();
}
async function upSent(env, id) {
  if (!env.DB) return false;
  await upLedger(env);
  return (await env.DB.prepare("SELECT sent FROM uploads WHERE id = ?").bind(id).first())?.sent === 1;
}
// true: được quyền gửi lệnh tạo job
async function upClaim(env, id) {
  if (!env.DB) return true;
  const now = Date.now();
  const r = await env.DB.prepare("INSERT INTO uploads (id, sent, at) VALUES (?, 0, ?) ON CONFLICT(id) DO UPDATE SET at = excluded.at WHERE sent = 0 AND at < ?")
    .bind(id, now, now - UP_CLAIM_MS).run();
  return !!r.meta?.changes;
}

async function uploadApi(req, env, path) {
  const q = new URL(req.url).searchParams;
  const body = path === "/api/upload/part" || req.method !== "POST" ? {} : await req.json().catch(() => ({}));
  const id = String((path === "/api/upload/part" || req.method === "GET" ? q.get("id") : body.id) || "");
  if (!UP_ID.test(id)) return json({ error: "Mã tải lên không hợp lệ" }, 400);

  if (path === "/api/upload/status" && req.method === "GET") {
    if (await upSent(env, id)) return json({ done: true, parts: [] });
    const parts = await partsOf(env, await sourceRelease(env), id);
    return json({ parts: parts.filter((p) => p.ok).map((p) => ({ n: p.n, size: p.size })) });
  }
  if (path === "/api/upload/part" && req.method === "POST") {
    const n = +q.get("n"), size = +req.headers.get("content-length");
    if (!Number.isInteger(n) || n < 1 || n > 999 || !(size > 0) || size > UP_PART_MAX || !req.body) return json({ error: "Phần tải lên không hợp lệ" }, 400);
    const release = await sourceRelease(env);
    // gửi lại một phần đã có (hoặc dở dang): xóa bản cũ trước
    for (const p of await partsOf(env, release, id)) if (p.n === n) await dropAsset(env, p.asset);
    const url = `${env.GH_UPLOAD || "https://uploads.github.com"}/repos/${env.GH_REPO}/releases/${release.id}/assets?name=${id}.part${String(n).padStart(3, "0")}`;
    const r = await ghApi(env, "POST", url, { body: req.body, duplex: "half", headers: { "content-type": "application/octet-stream", "content-length": String(size) } });
    if (!r.ok) return json({ error: `GitHub không nhận phần ${n}: HTTP ${r.status}` }, 502);
    return json({ ok: true });
  }
  if (path === "/api/upload/cancel" && req.method === "POST") {
    for (const p of await partsOf(env, await sourceRelease(env), id)) await dropAsset(env, p.asset);
    return json({ ok: true });
  }
  if (path === "/api/upload/done" && req.method === "POST") {
    const type = body.type || "single", name = String(body.name || "").trim().slice(0, 100), season = num(body.season);
    const title = String(body.title || "").replace(/[\r\n]+/g, " ").trim().slice(0, 150);
    if (!["single", "series", "album", "movie", "video"].includes(type)) return json({ error: "Kiểu không hợp lệ" }, 400);
    if (["series", "album"].includes(type) && !slug(name)) return json({ error: "Cần tên bộ hoặc album" }, 400);
    // không mã hóa: file gốc nằm trong release công khai cho tới khi xử lý xong (chủ repo đã chấp nhận)
    if (!CATS.includes(body.category)) return json({ error: "Thiếu loại phim" }, 400);
    // 0001 phải dùng mã ngẫu nhiên "x...", không chứa tên phim
    if ((body.category === "sensitive") !== /^x[0-9a-f]{20}$/.test(id)) return json({ error: "Mã phim không khớp loại" }, 400);
    if (!["auto", "b", "slice"].includes(body.mode)) return json({ error: "Thiếu chế độ" }, 400);
    // kiểm tra trước các phần: job chạy xong đã dọn các phần thì vẫn phải trả "đã nhận"
    if (await upSent(env, id)) return json({ ok: true, id });
    const count = Math.trunc(+body.parts), size = +body.size;
    const parts = (await partsOf(env, await sourceRelease(env), id)).filter((p) => p.ok);
    const have = new Set(parts.map((p) => p.n));
    if (!(count >= 1 && count <= 999) || parts.length !== count || [...Array(count).keys()].some((i) => !have.has(i + 1))
      || parts.reduce((t, p) => t + p.size, 0) !== size) return json({ error: "Chưa đủ phần, hãy tải tiếp" }, 409);
    const album = type === "single" ? "" : !["series", "album"].includes(type) ? JSON.stringify({ type }) : JSON.stringify({ type, name, ...(type === "series" && season ? { season } : {}) });
    const on_reencode = body.on_reencode === "skip" ? "skip" : "auto";
    if (!(await upClaim(env, id))) return json({ error: "Đang tạo job cho file này, đợi một chút" }, 409);
    try {
      await run(env, { action: "add", source_file: `${id}.part001`, video_id: id, title, category: body.category, mode: body.mode, on_reencode, album,
        ...(body.keep_bitrate === true ? { cap_mbps: "source" } : {}), ...(body.codec === "h265" ? { codec: "h265" } : {}), ...(body.no_subs === true ? { no_subs: "true" } : {}) });
    } catch (e) {
      if (env.DB) await env.DB.prepare("DELETE FROM uploads WHERE id = ?").bind(id).run();
      throw e;
    }
    if (env.DB) await env.DB.prepare("UPDATE uploads SET sent = 1 WHERE id = ?").bind(id).run();
    return json({ ok: true, id });
  }
  return json({ error: "Không tìm thấy" }, 404);
}

async function api(req, env, path) {
  const method = req.method;
  if (path.startsWith("/api/s/")) return sensPublic(req, env, path);
  if (path === "/api/public/server" && method === "GET") return srvPublic(env);
  if (path === "/api/runner/registry" && method === "POST") {
    const key = (/^Bearer (.+)$/.exec(req.headers.get("authorization") || "") || [])[1] || "";
    if ((await sign(env, "p" + key)) !== (await sign(env, "p" + env.ADMIN_PASSWORD))) {
      if (env.LIMITER && !(await env.LIMITER.limit({ key: "r" + (req.headers.get("cf-connecting-ip") || "?") })).success) return json({ error: "Thử quá nhiều lần" }, 429);
      return json({ error: "Sai khóa" }, 401);
    }
    return registry(env, await req.json().catch(() => ({})));
  }
  if (path === "/api/runner/coord" && method === "POST") {
    const denied = await runnerOk(req, env);
    if (denied) return denied;
    return coord(env, await req.json().catch(() => ({})));
  }
  if (path === "/api/runner/meta" && method === "POST") {
    const denied = await runnerOk(req, env);
    if (denied) return denied;
    return scanStore(env, await req.json().catch(() => ({})));
  }
  if (path === "/api/runner/sens" && method === "POST") {
    const denied = await runnerOk(req, env);
    if (denied) return denied;
    return sensStore(env, await req.json().catch(() => null));
  }
  const rth = /^\/api\/runner\/sthumb\/([^/]+)$/.exec(path);
  if (rth && method === "POST") {
    const denied = await runnerOk(req, env);
    if (denied) return denied;
    const buf = await req.arrayBuffer();
    const u8 = new Uint8Array(buf);
    if (!env.PIKPAK || !ID.test(rth[1]) || !buf.byteLength || buf.byteLength > THUMB_MAX || u8[0] !== 0xff || u8[1] !== 0xd8) return json({ error: "Ảnh không hợp lệ (cần JPEG dưới 2 MB)" }, 400);
    await env.PIKPAK.put("sth:" + rth[1], buf);
    return json({ ok: true });
  }
  if (path.startsWith("/api/upload/")) {   // thân yêu cầu là dữ liệu file: xử lý trước khi đọc JSON
    if (method !== "GET" && req.headers.get("origin") !== new URL(req.url).origin) return json({ error: "Sai nguồn gửi" }, 403);
    if (!(await authed(req, env))) return json({ error: "Cần đăng nhập" }, 401);
    if (method !== "GET") jobsCache.at = 0;
    try { return await uploadApi(req, env, path); } catch (e) { return json({ error: e.message }, 502); }
  }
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
  if (path.startsWith("/api/runner/") && method === "GET") {   // runner GitHub xác thực bằng mật khẩu dashboard
    const key = (/^Bearer (.+)$/.exec(req.headers.get("authorization") || "") || [])[1] || "";
    if ((await sign(env, "p" + key)) !== (await sign(env, "p" + env.ADMIN_PASSWORD))) {
      if (env.LIMITER && !(await env.LIMITER.limit({ key: "r" + (req.headers.get("cf-connecting-ip") || "?") })).success) return json({ error: "Thử quá nhiều lần" }, 429);
      return json({ error: "Sai khóa" }, 401);
    }
    if (path === "/api/runner/subfile") {
      const k = new URL(req.url).searchParams.get("key") || "";
      const raw = SUB_KEY.test(k) && env.PIKPAK ? await env.PIKPAK.get("subfile:" + k) : null;
      if (!raw) return json({ error: "Không có file sub (đã hết hạn 7 ngày?)" }, 404);
      return json(JSON.parse(raw));
    }
    if (path === "/api/runner/progress") {
      const id = new URL(req.url).searchParams.get("id") || "", raw = req.headers.get("x-progress") || "";
      if (!ID.test(id) || !env.PROGRESS || raw.length > 1000) return json({ error: "Dữ liệu không hợp lệ" }, 400);
      let p; try { p = JSON.parse(raw); } catch { return json({ error: "Dữ liệu không hợp lệ" }, 400); }
      await setProgress(env, id, p);
      return json({ ok: true });
    }
    if (path === "/api/runner/torrent") {
      const k = new URL(req.url).searchParams.get("key") || "";
      const data = SUB_KEY.test(k) && env.PIKPAK ? await env.PIKPAK.get("torrent:" + k) : null;
      return data ? json({ data }) : json({ error: "Không có file torrent (đã hết hạn 7 ngày?)" }, 404);
    }
    if (path === "/api/runner/cookie") {
      const q = new URL(req.url).searchParams, k = q.get("key") || "";
      const raw = SUB_KEY.test(k) && env.PIKPAK ? await env.PIKPAK.get("cookie:" + k) : null;
      if (!raw) return json({ error: "Không có cookie (đã dùng hoặc hết hạn)" }, 404);
      if (q.get("done") === "1") await env.PIKPAK.delete("cookie:" + k);   // tải xong thì xóa ngay
      return json(JSON.parse(raw));
    }
    if (path !== "/api/runner/pikpak") return json({ error: "Không tìm thấy" }, 404);
    const id = new URL(req.url).searchParams.get("account") || "";
    const a = PK_ID.test(id) ? (await pkLoad(env))[id] : null;
    if (!a) return json({ error: `Không có tài khoản PikPak "${id.slice(0, 32)}" trong dashboard` }, 404);
    return json({ token: a.token, exp: a.exp || null, label: a.label });
  }
  if (!(await authed(req, env))) return json({ error: "Cần đăng nhập" }, 401);
  if (path === "/api/ws") {
    if (req.headers.get("origin") !== new URL(req.url).origin || !env.PROGRESS) return json({ error: "Không hợp lệ" }, 403);
    return progress(env).fetch(req);
  }

  if (path === "/api/pikpak" && method === "GET") {   // không bao giờ trả token đầy đủ về trình duyệt
    const all = await pkLoad(env);
    return json({ accounts: Object.entries(all).map(([id, a]) => ({ id, label: a.label, hint: pkMask(a.token), exp: a.exp || null, added: a.added })).sort((x, y) => x.label.localeCompare(y.label, "vi")) });
  }
  if (path === "/api/pikpak" && method === "POST") {
    const label = String(body.label || "").trim().slice(0, 40);
    const id = slug(label).slice(0, 32).replace(/-$/, "");
    const token = String(body.token || "").replace(/\s+/g, "");
    const days = Number.isInteger(+body.days) && +body.days >= 0 && +body.days <= 365 ? +body.days : -1;
    if (!PK_ID.test(id)) return json({ error: "Cần tên tài khoản (chữ, số, gạch ngang)" }, 400);
    if (token.length < 20 || token.length > 4000) return json({ error: "Token không đúng độ dài" }, 400);
    if (days < 0) return json({ error: "Hạn dùng không hợp lệ" }, 400);
    const all = await pkLoad(env);
    if (!all[id] && Object.keys(all).length >= PK_MAX) return json({ error: `Tối đa ${PK_MAX} tài khoản` }, 400);
    all[id] = { label, token, exp: days ? new Date(Date.now() + days * 864e5).toISOString() : null, added: new Date().toISOString() };
    await env.PIKPAK.put("accounts", JSON.stringify(all));
    return json({ ok: true, id });
  }
  const pkDel = /^\/api\/pikpak\/([^/]+)$/.exec(path);
  if (pkDel && method === "DELETE" && PK_ID.test(pkDel[1])) {
    const all = await pkLoad(env);
    delete all[pkDel[1]];
    await env.PIKPAK.put("accounts", JSON.stringify(all));
    return json({ ok: true });
  }

  if (path === "/api/server" && method === "GET") return json({ items: await srvLoad(env) });
  if (path === "/api/server" && method === "POST") return srvSave(env, body);
  if (path === "/api/library" && method === "GET") return json({ videos: await fullVideos(env) });
  const sth = /^\/api\/sthumb\/([^/]+)$/.exec(path);
  if (sth && method === "GET" && ID.test(sth[1])) return sthumbGet(env, sth[1]);
  if (path === "/api/coord" && method === "GET") return coordStatus(env);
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
    const { workflow_runs: main } = await gh(env, "workflows/pipeline.yml/runs?per_page=100");
    // run tạo phụ đề nằm ở workflow riêng; hỏi lỗi thì vẫn trả danh sách chính
    const subs = await autosubRuns(env).catch(() => []);
    const runs = [...main, ...subs].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
    let detail = 4;   // chỉ hỏi bước đang chạy của vài run đầu; album nhiều tập không làm hết hạn mức GitHub
    let rprobe = 4;   // Smart route: tối đa vài run mỗi lần hỏi, kết quả của run đã xong được nhớ tạm
    let probe = 5;    // run "add" vừa xong thành công: xem có dừng chờ quyết định không (kết quả nhớ tạm, mỗi run hỏi một lần)
    const out = await Promise.all(runs.map(async (r) => {
      const job = { id: r.id, name: r.display_title, status: r.status, conclusion: r.conclusion, url: r.html_url, at: r.created_at, started: r.run_started_at, ended: r.updated_at };
      if (r.status === "in_progress" && detail-- > 0) {
        const steps = (await gh(env, `runs/${r.id}/jobs`)).jobs.flatMap((j) => j.steps || []);   // run có 2 job: encode + deploy
        job.step = steps.find((s) => s.status === "in_progress")?.name;
        job.done = steps.filter((s) => s.status === "completed").length;
        job.total = steps.length;
      }
      if (/^add:/.test(r.display_title || "") && Date.now() - new Date(r.created_at) < DECIDE_DAYS * 864e5
        && (routeCache.has(r.id) || (r.conclusion !== "cancelled" && rprobe-- > 0))) {
        const rt = await routesOf(env, r).catch(() => []);
        if (rt.length) job.route = rt;
      }
      if (r.status === "completed" && r.conclusion === "success" && /^add:/.test(r.display_title || "")
        && Date.now() - new Date(r.created_at) < DECIDE_DAYS * 864e5 && (decisionCache.has(r.id) || probe-- > 0)) {
        const d = await decisionOf(env, r).catch(() => null);
        if (d && (d.error || !supersededBy(runs, r, d.id))) job.decision = publicDecision(d);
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
  const keep = /^\/api\/jobs\/(\d+)\/keep$/.exec(path);
  if (keep && method === "POST") {   // Giữ nguyên: chạy tiếp từ file đã lưu, cắt nhanh, không mã hóa. Không có endpoint mã hóa hay hủy.
    const r = await gh(env, `runs/${keep[1]}`);
    if (r.status !== "completed" || r.conclusion !== "success" || !/^add:/.test(r.display_title || "")) return json({ error: "Job này không chờ quyết định" }, 400);
    const d = await decisionOf(env, r);
    if (!d || d.error) return json({ error: d?.error || "Job này không chờ quyết định" }, 400);
    if (!d.keep) return json({ error: "Không giữ nguyên được. Hãy gửi lại link với 'Tự mã hóa' nếu muốn mã hóa." }, 400);
    const { workflow_runs: recent } = await gh(env, "workflows/pipeline.yml/runs?per_page=30");
    if (supersededBy(recent, r, d.id)) return json({ error: "Phim này đã được chạy tiếp rồi" }, 409);
    let album = "";
    if (d.album) {   // chỉ nhận JSON đúng dạng do /api/movies tạo ra
      try { const a = JSON.parse(d.album); if (!a || typeof a !== "object" || !["series", "album", "movie", "video"].includes(a.type)) throw 0; album = JSON.stringify(a); }
      catch { return json({ error: "Thông tin bộ phim không hợp lệ" }, 400); }
    }
    await run(env, { action: "add", source_file: d.src, video_id: d.id, title: d.title, category: d.category, mode: "auto", on_reencode: "skip", album, ...(d.no_subs ? { no_subs: "true" } : {}), ...(d.sub_ops ? { sub_ops: d.sub_ops } : {}) });
    decisionCache.delete(r.id);   // đọc lại ở lần xem sau (thẻ ẩn nhờ run mới cùng mã video)
    return json({ ok: true, id: d.id });
  }
  if (path === "/api/magnet/scan" && method === "POST") {   // dán nhiều magnet: một run lấy metadata cả đợt
    if (!env.PIKPAK) throw new Error("Chưa gắn KV PIKPAK");
    const seen = new Set(), urls = [];
    for (const raw of Array.isArray(body.urls) ? body.urls : []) {
      const u = String(raw || "").trim(), m = MAGNET.exec(u);
      if (!m || u.length > 4000) return json({ error: "Magnet không hợp lệ (cần magnet:?xt=urn:btih:...)" }, 400);
      const k = m[1].toLowerCase();
      if (!seen.has(k)) { seen.add(k); urls.push(u); }
    }
    if (!urls.length || urls.length > SCAN_MAX) return json({ error: `Cần từ 1 đến ${SCAN_MAX} magnet` }, 400);
    if (urls.join("\n").length > 60000) return json({ error: "Tổng độ dài các magnet quá lớn, hãy chia làm nhiều lần" }, 400);   // giới hạn input workflow_dispatch
    const id = crypto.randomUUID().replace(/-/g, "").slice(0, 8);
    await env.PIKPAK.put("mscan:" + id, JSON.stringify({ count: urls.length, at: Date.now() }), { expirationTtl: SCAN_TTL });
    await gh(env, "workflows/magnet-scan.yml/dispatches", { ref: env.GH_REF || "main", inputs: { source_urls: urls.join("\n"), req: id } });
    return json({ req: id, count: urls.length, urls });
  }
  if (path === "/api/magnet/scan" && method === "GET") {   // ?req=<mã>&have=0,2: chỉ trả các số thứ tự chưa có
    const q = new URL(req.url).searchParams, id = q.get("req") || "";
    if (!SCAN_ID.test(id) || !env.PIKPAK) return json({ error: "Mã yêu cầu không hợp lệ" }, 400);
    const head = await env.PIKPAK.get("mscan:" + id);
    if (!head) return json({ error: "Kết quả quét đã hết hạn, hãy lấy thông tin lại" }, 404);
    const { count } = JSON.parse(head), have = new Set((q.get("have") || "").split(",").filter(Boolean).map(Number)), items = {};
    await Promise.all(Array.from({ length: count }, (_, n) => n).filter((n) => !have.has(n))
      .map(async (n) => { const v = await env.PIKPAK.get(`mscan:${id}:${n}`); if (v) items[n] = JSON.parse(v); }));
    return json({ count, items });
  }
  if (path === "/api/magnet/list" && method === "POST") {
    const url = String(body.url || "").trim();
    if (!MAGNET.test(url) || url.length > 4000) return json({ error: "Magnet không hợp lệ (cần magnet:?xt=urn:btih:...)" }, 400);
    const id = crypto.randomUUID().slice(0, 8);
    await gh(env, "workflows/magnet-list.yml/dispatches", { ref: env.GH_REF || "main", inputs: { source_url: url, req: id } });
    return json({ req: id });
  }
  if (path === "/api/magnet/list" && method === "GET") {
    const id = new URL(req.url).searchParams.get("req") || "";
    const r = ((await gh(env, "workflows/magnet-list.yml/runs?per_page=15")).workflow_runs || []).find((x) => x.display_title === `magnet-list [${id}]`);
    if (!r || r.status !== "completed") return json({ status: r ? r.status : "queued" });
    const job = ((await gh(env, `runs/${r.id}/jobs`)).jobs || [])[0];
    const log = job ? await ghRepo(env, `actions/jobs/${job.id}/logs`, undefined, true) : "";
    const hit = [...log.matchAll(/VCDN_MAGNET_FILES (\{.*\})\s*$/gm)].at(-1);
    if (!hit) return json({ error: "Không lấy được danh sách file (không có peer?). Xem log job magnet-list trên GitHub" }, 422);
    return json({ status: "completed", list: JSON.parse(hit[1]) });
  }
  if (path === "/api/seglab" && method === "POST") {   // HLS Segment Lab: chạy riêng, không đụng pipeline production
    const raw = String(body.url || "").trim();
    if (!/^https?:\/\/\S+/i.test(raw) || raw.length > 2000) return json({ error: "Cần link http(s): Drive, Yandex Disk, M3U8 hoặc file trực tiếp" }, 400);
    const clip = Number.isInteger(+body.clip) && +body.clip >= 0 && +body.clip <= 30 ? +body.clip : 5;
    const cap = +body.cap >= 1 && +body.cap <= 20 ? +body.cap : 8;
    const modes = ["A,B", "A", "B"].includes(body.modes) ? body.modes : "A,B";
    const id = crypto.randomUUID().replace(/-/g, "").slice(0, 8);
    await gh(env, "workflows/seg-lab.yml/dispatches", { ref: env.GH_REF || "main", inputs: { source_url: raw, clip_minutes: String(clip), cap_mbps: String(cap), modes, req: id } });
    return json({ req: id });
  }
  if (path === "/api/seglab" && method === "GET") {
    const id = new URL(req.url).searchParams.get("req") || "";
    if (!/^[a-f0-9]{8}$/.test(id)) return json({ error: "Mã yêu cầu không hợp lệ" }, 400);
    const r = ((await gh(env, "workflows/seg-lab.yml/runs?per_page=15")).workflow_runs || []).find((x) => x.display_title === `seg-lab [${id}]`);
    if (!r) return json({ status: "queued" });
    if (r.status !== "completed") return json({ status: r.status, url: r.html_url });
    const jobs = (await gh(env, `runs/${r.id}/jobs`)).jobs || [];
    const job = jobs.find((j) => j.name === "lab") || jobs[0];   // run có thêm job seq/publish: lấy đúng job lab
    const log = job ? await ghRepo(env, `actions/jobs/${job.id}/logs`, undefined, true) : "";
    const hit = [...log.matchAll(/VCDN_SEGLAB (\{.*\})\s*$/gm)].at(-1);
    if (!hit) return json({ status: "completed", url: r.html_url, error: `Lab không ra báo cáo (kết quả: ${r.conclusion || "?"}). Xem log trên GitHub` });
    let report;
    try { report = JSON.parse(hit[1]); } catch { return json({ status: "completed", url: r.html_url, error: "Báo cáo không đọc được" }); }
    return json({ status: "completed", url: r.html_url, report });
  }
  if (path === "/api/torrent" && method === "POST") {
    if (!env.PIKPAK) throw new Error("Chưa gắn KV PIKPAK");
    const data = String(body.data || "");
    let head = "";
    try { head = atob(data).slice(0, 1); } catch { /* báo lỗi ở dưới */ }
    if (head !== "d" || data.length > SUB_MAX_B64) return json({ error: "File .torrent không hợp lệ hoặc quá lớn" }, 400);
    const key = crypto.randomUUID().replace(/-/g, "");
    await env.PIKPAK.put("torrent:" + key, data, { expirationTtl: 7 * 86400 });
    return json({ src: "torrent:" + key });
  }
  if (path === "/api/magnet/progress" && method === "GET") {
    const ids = (new URL(req.url).searchParams.get("ids") || "").split(",").filter((i) => ID.test(i)).slice(0, 40);
    if (!env.PROGRESS) return json({});
    return json(await (await progress(env).fetch("https://do/?ids=" + ids.join(","))).json());
  }
  if (path === "/api/srccookie" && method === "POST") {   // app gửi cookie tạm cho MỘT job; lệnh chạy chỉ mang mã
    if (!env.PIKPAK) return json({ error: "Chưa gắn KV PIKPAK" }, 503);
    const jar = (Array.isArray(body.jar) ? body.jar : []).slice(0, 6)
      .map((e) => ({ host: String(e?.host || "").toLowerCase(), cookie: String(e?.cookie || "") }))
      .filter((e) => /^[a-z0-9.-]{1,253}$/.test(e.host) && e.cookie && e.cookie.length <= 8000 && !/[\r\n]/.test(e.cookie));
    if (!jar.length) return json({ error: "Không có cookie hợp lệ" }, 400);
    const ua = String(body.ua || "").replace(/[^\x20-\x7e]/g, "").slice(0, 400);
    const key = crypto.randomUUID().replace(/-/g, "");
    await env.PIKPAK.put("cookie:" + key, JSON.stringify({ jar, ua }), { expirationTtl: COOKIE_TTL });
    return json({ key });
  }
  if (path === "/api/movies" && method === "POST") {
    const type = body.type || "single";
    const title = String(body.title || "").trim().slice(0, 150);
    const name = String(body.name || "").trim().slice(0, 100);
    const links = (Array.isArray(body.links) ? body.links : [body.drive_url]).map((s) => firstLink(String(s || "").trim())).filter(Boolean);
    const titleOf = new Map();   // tên riêng từng link (cùng thứ tự với body.links)
    if (Array.isArray(body.titles) && Array.isArray(body.links)) body.links.forEach((l, i) => {
      const k = firstLink(String(l || "").trim()), t = String(body.titles[i] || "").replace(/[\r\n]+/g, " ").trim().slice(0, 150);
      if (t && !titleOf.has(k)) titleOf.set(k, t);
    });
    // link trang xem đi kèm (cùng thứ tự với body.links): gửi "link trang-xem", fetch.py dùng link thứ hai làm Referer
    const refOf = new Map();
    if (Array.isArray(body.referers) && Array.isArray(body.links)) for (const [i, l] of body.links.entries()) {
      const r = String(body.referers[i] || "").trim();
      if (!r) continue;
      if (!/^https?:\/\/[^\s|]+$/i.test(r) || r.length > 2000) return json({ error: "Link trang xem không hợp lệ" }, 400);
      refOf.set(firstLink(String(l || "").trim()), r.replace(/[.,;)]+$/, ""));
    }
    const withRef = (l) => (refOf.has(l) ? `${l} ${refOf.get(l)}` : l);
    if (!["single", "series", "album", "movie", "video"].includes(type)) return json({ error: "Kiểu không hợp lệ" }, 400);
    if (!links.length || links.length > MAX_LINKS) return json({ error: `Cần từ 1 đến ${MAX_LINKS} link` }, 400);
    const seen = new Set(), unique = [];
    for (const link of links) {   // bỏ link trùng (cùng ID file Drive)
      let key = link;
      try { key = driveId(new URL(link)) || link; } catch { /* link hỏng báo lỗi ở vòng kiểm tra dưới */ }
      const bt = /^magnet:.*btih:([a-z0-9]+)/i.exec(link); if (bt) key = `btih:${bt[1].toLowerCase()}`;
      if (!seen.has(key)) { seen.add(key); unique.push(link); }
    }
    const skipped = links.length - unique.length;
    links.splice(0, links.length, ...unique);
    const magnet_files = String(body.magnet_files || "").trim();   // số thứ tự file trong torrent, chỉ cho một magnet
    if (!/^\d{0,4}$/.test(magnet_files) || (magnet_files && (links.length !== 1 || !(/^magnet:/i.test(links[0]) || TORRENT.test(links[0]))))) return json({ error: "Số thứ tự file chỉ dùng với MỘT magnet" }, 400);
    const eps = Array.isArray(body.episodes) ? body.episodes : [];   // nhiều file của MỘT magnet, mỗi file một job
    if (eps.length && (eps.length > MAX_LINKS || links.length !== 1 || !(/^magnet:/i.test(links[0]) || TORRENT.test(links[0]))
      || !eps.every((e) => e && num(e.file) && Array.isArray(e.subs) && e.subs.length <= MAX_EP_SUBS && e.subs.every(num)
        && (type !== "series" || (num(e.season) && num(e.episode))))))
      return json({ error: `Chọn từ 1 đến ${MAX_LINKS} file, phim bộ cần đủ season và số tập` }, 400);
    for (const link of links) {
      if (/^magnet:/i.test(link)) {   // magnet không có tên máy chủ: kiểm tra riêng
        if (!MAGNET.test(link) || link.length > 4000) return json({ error: "Magnet không hợp lệ (cần magnet:?xt=urn:btih:...)" }, 400);
        continue;
      }
      if (TORRENT.test(link)) {
        if (!env.PIKPAK || !(await env.PIKPAK.get(link))) return json({ error: "File torrent đã hết hạn, hãy chọn lại" }, 400);
        continue;
      }
      let url;
      try { url = new URL(link); } catch { return json({ error: `Link không hợp lệ: ${link.slice(0, 80)}` }, 400); }
      if (!["https:", "http:"].includes(url.protocol) || url.username || link.length > 4000)
        return json({ error: `Link không được hỗ trợ: ${url.hostname}` }, 400);
      if (driveId(url) === "" && ["drive.google.com", "docs.google.com"].includes(url.hostname) && url.pathname.includes("/folders/")) return json({ error: "Dán link từng file, chưa hỗ trợ link thư mục" }, 400);
    }
    const cookie_key = String(body.cookie_key || "");
    if (cookie_key && (!SUB_KEY.test(cookie_key) || links.length !== 1 || !/^https?:/i.test(links[0]))) return json({ error: "Cookie chỉ dùng cho MỘT link http(s)" }, 400);
    if (["series", "album"].includes(type) && !slug(name)) return json({ error: "Cần tên bộ hoặc album" }, 400);
    if (!CATS.includes(body.category) || !["auto", "b", "slice"].includes(body.mode))
      return json({ error: "Thiếu loại phim hoặc chế độ" }, 400);
    const on_reencode = body.on_reencode === undefined ? "ask" : body.on_reencode;
    if (!REENCODE.includes(on_reencode)) return json({ error: "Lựa chọn 'Khi phải mã hóa lại' không hợp lệ" }, 400);
    const season = num(body.season);
    const pikpak = String(body.pikpak || "");
    if (pikpak && (!PK_ID.test(pikpak) || !(await pkLoad(env))[pikpak])) return json({ error: "Tài khoản PikPak không tồn tại, hãy thêm ở Cài đặt" }, 400);
    const album = type === "single" ? "" : !["series", "album"].includes(type) ? JSON.stringify({ type }) : JSON.stringify({ type, name, ...(type === "series" && season ? { season } : {}) });
    // codec chỉ gửi khi chọn H.265; bỏ trống thì workflow dùng H.264
    const keep = { ...(body.keep_bitrate === true ? { cap_mbps: "source" } : {}), ...(body.codec === "h265" ? { codec: "h265" } : {}) };
    const no_subs = body.no_subs === true;   // bỏ sub có sẵn trong file (áp dụng cho mọi link)
    let sub_ops = "";
    if (body.subfile) {   // sub mới chỉ gắn cho phim lẻ một link
      if (["series", "album"].includes(type) || links.length !== 1) return json({ error: "Sub mới chỉ gắn lúc thêm phim lẻ một link. Phim bộ/album: gắn sau ở Thư viện" }, 400);
      try { const ops = subOps({ add: [body.subfile] }); await subFileOk(env, ops); sub_ops = JSON.stringify(ops); }
      catch (e) { return json({ error: e.message }, 400); }
    }
    const extra = { ...keep, ...(pikpak ? { pikpak_account: pikpak } : {}), ...(no_subs ? { no_subs: "true" } : {}) };
    // từ 2 link và không chọn "Hỏi tôi": một run duy nhất, encode song song, đăng một lần
    if (!eps.length && links.length > 1 && on_reencode !== "ask") {
      await run(env, { action: "add", source_urls: links.map((l) => withRef(l).replace(/\|/g, "%7C")).join("\n"),
        titles: JSON.stringify(links.map((l) => titleOf.get(l) || "")), title: `Đợt ${links.length} phim`,
        category: body.category, on_reencode, mode: body.mode, album, ...extra });
      return json({ ids: [], batch: links.length, skipped });
    }
    const ids = [];
    const jobs = eps.length ? eps.map((e) => ({ link: links[0], e })) : links.map((link) => ({ link }));
    for (const { link, e } of jobs) {   // gửi lần lượt để hàng đợi giữ đúng thứ tự dán
      const files = e ? [num(e.file), e.subs.map(num).join(",")].filter(Boolean).join(":") : magnet_files;
      const info = e && type === "series" ? JSON.stringify({ type, name, season: num(e.season), episode: num(e.episode) }) : album;
      // đuôi ngẫu nhiên: trùng tên không được đè phim cũ
      // loại sensitive (0001): ID ngẫu nhiên hoàn toàn, không chứa tên phim nên link không lộ tên và khó đoán
      const video_id = body.category === "sensitive" ? `x${crypto.randomUUID().replace(/-/g, "").slice(0, 20)}` : `${slug(name || title) || "video"}-${crypto.randomUUID().slice(0, 6)}`;
      try {
        await run(env, { action: "add", source_url: cookie_key ? `${withRef(link)} ck:${cookie_key}` : withRef(link), video_id, title: titleOf.get(link) || (jobs.length === 1 ? title : ""), category: body.category, on_reencode, mode: body.mode, album: info, ...keep, ...(pikpak ? { pikpak_account: pikpak } : {}), ...(no_subs ? { no_subs: "true" } : {}), ...(sub_ops ? { sub_ops } : {}), ...(files ? { magnet_files: files } : {}) });
      } catch (e) {
        return json({ error: `Mới gửi được ${ids.length}/${jobs.length} job. ${e.message}`, sent: ids.length }, 502);
      }
      if ((/^magnet:/i.test(link) || TORRENT.test(link)) && env.PROGRESS) await setProgress(env, video_id, { stage: "queued" }).catch(() => {});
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
  if (path === "/api/subfile" && method === "POST") {   // tải file sub lên KV; trả mã để gắn vào phim
    if (!env.PIKPAK) throw new Error("Chưa gắn KV PIKPAK. Thêm quyền Workers KV Storage: Edit cho API token Cloudflare rồi chạy lại workflow Deploy dashboard");
    // kiểm đuôi trên tên ĐẦY ĐỦ rồi mới rút gọn (cắt trước thì tên dài bị mất đuôi và bị báo sai)
    const full = String(body.name || "").trim().split(/[\\/]/).pop();
    const ext = (SUB_EXT.exec(full) || [])[0];
    if (!ext) return json({ error: "Chỉ nhận file .srt, .vtt, .ass, .ssa" }, 400);
    const name = full.slice(0, full.length - ext.length).slice(0, 100) + ext;
    const data = String(body.data || "");
    if (!data || data.length > SUBFILE_MAX_B64) return json({ error: "File sub rỗng hoặc quá lớn (tối đa khoảng 5 MB)" }, 400);
    try { atob(data); } catch { return json({ error: "File sub không đọc được" }, 400); }
    const key = crypto.randomUUID().replace(/-/g, "");
    await env.PIKPAK.put("subfile:" + key, JSON.stringify({ name, data }), { expirationTtl: 7 * 86400 });
    return json({ key });
  }
  const subList = /^\/api\/subs\/([^/]+)$/.exec(path);
  if (subList && method === "GET" && ID.test(subList[1])) {   // danh sách sub hiện có của một phim
    const v = (await fullVideos(env))[subList[1]];
    if (!v || !v.master) return json({ error: "Không tìm thấy phim" }, 404);
    return json({ subs: await masterSubs(env, v) });
  }
  if (path === "/api/subedit" && method === "POST") {   // xóa chọn lọc / thêm sub cho một phim đã đăng (không mã hóa lại)
    if (!ID.test(body.id)) return json({ error: "Mã phim không hợp lệ" }, 400);
    let ops;
    try { ops = subOps({ ...(body.remove !== undefined ? { remove: body.remove } : {}), ...(body.add !== undefined ? { add: body.add } : {}) }); }
    catch (e) { return json({ error: e.message }, 400); }
    await subFileOk(env, ops);
    const v = (await fullVideos(env))[body.id];
    if (!v || !Number.isInteger(+v.site)) return json({ error: "Không tìm thấy phim" }, 404);
    if (ops.remove && !ops.add) {   // chỉ xóa: báo ngay nếu phim không có sub để xóa
      const have = (await masterSubs(env, v)).map((x) => x.dir);
      if (!have.length) return json({ error: "Phim này không có phụ đề" }, 400);
      if (ops.remove !== "all" && !ops.remove.some((d) => have.includes(d))) return json({ error: "Các sub đã chọn không còn trong phim" }, 400);
    }
    await run(env, { action: "repack", sub_ops: JSON.stringify(ops), site: String(v.site), video_id: body.id });
    return json({ ok: true });
  }
  if (path === "/api/drafts" || path === "/api/draftreq" || path === "/api/draft" || path.startsWith("/api/draft/")) return draftApi(req, env, path, body);
  if (path === "/api/autosub" && method === "POST") {   // tạo (hoặc tạo lại) bản dịch phụ đề cho một video
    if (!ID.test(body.id)) return json({ error: "Mã phim không hợp lệ" }, 400);
    const v = (await fullVideos(env))[body.id];
    if (!v || !v.master || !Number.isInteger(+v.site)) return json({ error: "Không tìm thấy phim" }, 404);
    const category = v.category || "normal";
    if (!["normal", "sensitive"].includes(category) || v.group?.type === "series") return json({ error: "Chỉ tạo phụ đề cho video Thường hoặc 0001, không áp dụng phim dài và phim bộ" }, 400);
    if ((await autosubRuns(env)).some((r) => r.status !== "completed" && (r.display_title || "").endsWith(`[${body.id}]`)))
      return json({ error: "Video này đang được tạo phụ đề" }, 409);
    const title = category === "sensitive" ? "" : String(v.title || "").replace(/[\r\n\[\]]+/g, " ").trim().slice(0, 100);
    if (!env.PIKPAK) return json({ error: "Chưa gắn KV PIKPAK" }, 503);
    // ghi chú đi qua KV, không qua input của workflow: log của repo công khai ai cũng đọc được
    const remove = Array.isArray(body.remove) ? body.remove.filter((d) => typeof d === "string" && SUB_DIR.test(d)).slice(0, 30) : [];
    await env.PIKPAK.put("draftreq:" + body.id, JSON.stringify({ note: String(body.note || "").trim().slice(0, 300), remove, auto: !body.raw && !!body.auto, raw: !!body.raw, ...(body.raw && Number.isInteger(+body.speakers) && +body.speakers >= 1 && +body.speakers <= 10 ? { speakers: +body.speakers } : {}) }), { expirationTtl: DRAFT_TTL });
    await gh(env, "workflows/autosub.yml/dispatches", { ref: env.GH_REF || "main", inputs: { video_id: body.id, title, model: ["helium", "flash", "lite", "groq"].includes(body.model) ? body.model : "auto" } });
    return json({ ok: true });
  }
  if (path === "/api/nosub" && method === "POST") {   // xóa toàn bộ sub của nhiều phim; báo phim nào không có sub
    const ids = Array.isArray(body.ids) ? [...new Set(body.ids)] : [];
    if (!ids.length || ids.length > 50 || !ids.every((i) => ID.test(i))) return json({ error: "Chọn từ 1 đến 50 video" }, 400);
    const videos = await fullVideos(env);
    const started = [], none = [], missing = [];
    for (const id of ids) {
      const v = videos[id];
      if (!v || !v.master || !Number.isInteger(+v.site)) { missing.push(id); continue; }
      let has;
      try { has = (await masterSubs(env, v)).length > 0; } catch (e) { return json({ error: `Không đọc được master của ${id}: ${e.message}`, started, none, missing }, 502); }
      if (!has) { none.push(id); continue; }
      try { await run(env, { action: "repack", sub_ops: JSON.stringify({ remove: "all" }), site: String(v.site), video_id: id }); }
      catch (e) { return json({ error: `Mới gửi được ${started.length}/${ids.length} phim. ${e.message}`, started, none, missing }, 502); }
      started.push(id);
    }
    return json({ started, none, missing });
  }
  if (path === "/api/group" && method === "POST") {
    const ids = Array.isArray(body.ids) ? body.ids : [];
    if (!ids.length || ids.length > 100 || !ids.every((i) => ID.test(i))) return json({ error: "Chọn từ 1 đến 100 video" }, 400);
    const album = { ids };
    if (body.type !== undefined) {
      if (!["series", "album", "none", "movie"].includes(body.type)) return json({ error: "Kiểu không hợp lệ" }, 400);
      album.type = body.type;
      if (!["none", "movie"].includes(body.type)) {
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
  if (path === "/api/tmdb" && method === "POST") {
    const ids = Array.isArray(body.ids) ? body.ids : [];
    if (!ids.length || ids.length > 300 || !ids.every((i) => ID.test(i))) return json({ error: "Chọn từ 1 đến 300 video" }, 400);
    const sens = await sensLoad(env);
    if (ids.some((i) => sens[i])) return json({ error: "Phim sensitive không gắn TMDB" }, 400);
    let tmdb = null; // tmdb_id = null nghĩa là gỡ
    if (body.tmdb_id !== null) {
      const id = Number(body.tmdb_id);
      if (!Number.isSafeInteger(id) || id <= 0 || !["movie", "tv"].includes(body.type)) return json({ error: "TMDB id hoặc loại không hợp lệ" }, 400);
      tmdb = { id, type: body.type };
      const s = body.season;
      if (body.type === "tv" && Number.isInteger(s) && s >= 0 && s <= 99) tmdb.season = s;
    }
    await run(env, { action: "relabel", video_id: ids[0], album: JSON.stringify({ ids, tmdb }) });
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

// Tiến độ tải. Số mới nhất nằm trong bộ nhớ; chỉ ghi đĩa khi đổi giai đoạn để còn kết quả cuối.
export class Progress {
  constructor(ctx) { this.ctx = ctx; this.live = new Map(); }
  async fetch(req) {
    if (req.headers.get("upgrade") === "websocket") {
      const [client, server] = Object.values(new WebSocketPair());
      this.ctx.acceptWebSocket(server);
      server.send(JSON.stringify(Object.fromEntries(this.live)));
      return new Response(null, { status: 101, webSocket: client });
    }
    if (req.method === "POST") {
      const { id, p } = await req.json();
      const old = this.live.get(id) || (await this.ctx.storage.get(id));
      this.live.set(id, p);
      if (!old || old.stage !== p.stage) await this.ctx.storage.put(id, p);
      for (const ws of this.ctx.getWebSockets()) { try { ws.send(JSON.stringify({ [id]: p })); } catch { /* đã đóng */ } }
      return new Response("ok");
    }
    const out = {};
    for (const id of (new URL(req.url).searchParams.get("ids") || "").split(",").filter(Boolean)) {
      const v = this.live.get(id) || (await this.ctx.storage.get(id));
      if (v) out[id] = v;
    }
    return new Response(JSON.stringify(out));
  }
}
const progress = (env) => env.PROGRESS.get(env.PROGRESS.idFromName("all"));
const setProgress = (env, id, p) => progress(env).fetch("https://do/", { method: "POST", body: JSON.stringify({ id, p }) });

export default {
  async fetch(req, env) {
    const path = new URL(req.url).pathname;
    if (path === "/xem" && env.HUB_URL) return Response.redirect(env.HUB_URL, 302);   // nút "Trang xem phim": mở trang chính
    if (!env.ADMIN_PASSWORD || !env.GH_TOKEN) return new Response("Chưa cấu hình secret", { status: 503 });
    if (path.startsWith("/api/")) return api(req, env, path).catch((e) => json({ error: e.message }, 502));
    return new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8", "x-frame-options": "DENY", "referrer-policy": "no-referrer" } });
  },
};

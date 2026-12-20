// Thử kho phim loại 0001 (sensitive) trong dashboard/worker.js: KV giả, catalog công khai giả, GitHub giả.
// Chạy: node --no-warnings scripts/test_sensitive.mjs   (Node 22+)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "../dashboard/worker.js"), "utf8").replace(/^import PAGE from .*$/m, 'const PAGE = "";');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "sens-"));
fs.writeFileSync(path.join(tmp, "w.mjs"), src);
const worker = (await import(pathToFileURL(path.join(tmp, "w.mjs")))).default;

const store = new Map();
const KV = {
  get: async (k, type) => { const v = store.get(k); if (v === undefined) return null; return type === "arrayBuffer" && typeof v !== "string" ? v : v; },
  put: async (k, v) => { store.set(k, v); },
  delete: async (k) => { store.delete(k); },
  list: async ({ prefix = "" } = {}) => ({ keys: [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })), list_complete: true }),
};
let hits = 0;
const LIMITER = { limit: async () => ({ success: ++hits <= 1000 }) };
const HUB = "https://hub.pages.dev", DASH = "https://dash.workers.dev";
const env = { ADMIN_PASSWORD: "mat-khau-dai-12", GH_TOKEN: "t", GH_REPO: "o/r", HUB_URL: HUB, PIKPAK: KV, LIMITER };

const publicVideos = { pub1: { status: "ready", site: 1, master: "https://s1/videos/pub1/1/master.m3u8", title: "Phim thuong", category: "normal" } };
const dispatches = [];
globalThis.fetch = async (url, init) => {
  url = String(url);
  if (url.startsWith(HUB + "/catalog/index.json")) return new Response(JSON.stringify({ videos: publicVideos }), { headers: { "content-type": "application/json" } });
  if (url.includes("/dispatches")) { dispatches.push(JSON.parse(init.body)); return new Response(null, { status: 204 }); }
  throw new Error("fetch bất ngờ: " + url);
};

const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4]);
const req = (p, { method = "GET", headers = {}, body, raw } = {}) =>
  worker.fetch(new Request(DASH + p, { method, headers, body: raw ?? (body === undefined ? undefined : JSON.stringify(body)) }), env);
const runner = (p, body, raw) => req(p, { method: "POST", headers: { authorization: "Bearer " + env.ADMIN_PASSWORD, ...(raw ? {} : { "content-type": "application/json" }) }, body, raw });

// ---- runner đẩy danh sách
const sens = {
  x1: { status: "ready", site: 1, master: "https://s1/videos/x1/1/master.m3u8", title: "Bí mật", category: "sensitive", sthumb: true },
  x2: { status: "ready", site: 2, master: "https://s2/videos/x2/1/master.m3u8", title: "Hai", category: "sensitive" },
};
assert.equal((await runner("/api/runner/sens", { videos: sens })).status, 200 && 200);
assert.equal((await req("/api/runner/sens", { method: "POST", headers: { authorization: "Bearer sai" }, body: { videos: sens } })).status, 401, "sai khóa runner");
let r = await (await runner("/api/runner/sens", { videos: sens })).json();
assert.deepEqual(r.need, ["x1"], "x1 có ảnh nhưng chưa upload");
assert.equal((await runner("/api/runner/sens", { videos: { "BAD ID": {} } })).status, 400);
assert.equal((await runner("/api/runner/sthumb/x1", null, new Uint8Array([1, 2, 3]))).status, 400, "không phải JPEG");
assert.equal((await runner("/api/runner/sthumb/x1", null, JPEG)).status, 200);
r = await (await runner("/api/runner/sens", { videos: sens })).json();
assert.deepEqual(r.need, [], "đã có ảnh");
r = await (await runner("/api/runner/sens", { videos: sens, fresh: ["x1"] })).json();
assert.deepEqual(r.need, ["x1"], "fresh buộc gửi lại ảnh");
console.log("ok   runner: đẩy danh sách + ảnh");

// ---- dashboard (cookie)
assert.equal((await req("/api/library")).status, 401, "chưa đăng nhập");
const login = await req("/api/login", { method: "POST", headers: { origin: DASH }, body: { password: env.ADMIN_PASSWORD } });
assert.equal(login.status, 200);
const cookie = login.headers.get("set-cookie").split(";")[0];
const lib = await (await req("/api/library", { headers: { cookie } })).json();
assert.deepEqual(Object.keys(lib.videos).sort(), ["pub1", "x1", "x2"], "dashboard thấy cả công khai và 0001");
assert.equal(lib.videos.x1.category, "sensitive");
assert.equal(lib.videos.x1.thumb, "/api/sthumb/x1");
assert.equal(lib.videos.x2.thumb, undefined);
assert.equal((await req("/api/sthumb/x1")).status, 401, "ảnh cần đăng nhập");
const th = await req("/api/sthumb/x1", { headers: { cookie } });
assert.equal(th.status, 200);
assert.deepEqual([...new Uint8Array(await th.arrayBuffer())], [...JPEG]);
assert.equal((await req("/api/sthumb/x2", { headers: { cookie } })).status, 404);
console.log("ok   dashboard: thư viện gộp + ảnh cần cookie");

// ---- trang công khai (token)
const O = { origin: HUB };
let pre = await req("/api/s/login", { method: "OPTIONS", headers: { ...O, "access-control-request-method": "POST" } });
assert.equal(pre.status, 204);
assert.equal(pre.headers.get("access-control-allow-origin"), HUB);
assert.equal((await req("/api/s/login", { method: "POST", headers: { origin: "https://evil.example" }, body: { password: env.ADMIN_PASSWORD } })).status, 403, "sai nguồn");
assert.equal((await req("/api/s/catalog")).status, 403, "không có Origin");
let bad = await req("/api/s/login", { method: "POST", headers: O, body: { password: "sai" } });
assert.equal(bad.status, 401);
assert.equal(bad.headers.get("access-control-allow-origin"), HUB, "lỗi vẫn có CORS để trình duyệt đọc được");
const ok = await req("/api/s/login", { method: "POST", headers: O, body: { password: env.ADMIN_PASSWORD } });
assert.equal(ok.status, 200);
const { token, exp } = await ok.json();
assert.ok(exp > Date.now() && exp - Date.now() <= 2 * 36e5 + 1000, "token sống 2 giờ");
const A = { ...O, authorization: "Bearer " + token };
assert.equal((await req("/api/s/catalog", { headers: O })).status, 401, "thiếu token");
assert.equal((await req("/api/s/catalog", { headers: { ...O, authorization: "Bearer " + token.slice(0, -3) + "AAA" } })).status, 401, "token giả");
assert.equal((await req("/api/s/catalog", { headers: { ...O, authorization: "Bearer " + login.headers.get("set-cookie").split("=")[1].split(";")[0] } })).status, 401, "cookie dashboard không dùng làm token");
const cat = await (await req("/api/s/catalog", { headers: A })).json();
assert.deepEqual(Object.keys(cat.videos).sort(), ["x1", "x2"], "chỉ phim 0001, không lộ phim công khai");
const t2 = await req("/api/s/thumb/x1", { headers: A });
assert.equal(t2.status, 200);
assert.equal(t2.headers.get("access-control-allow-origin"), HUB);
assert.equal((await req("/api/s/thumb/x1", { headers: O })).status, 401);
const realNow = Date.now;
Date.now = () => realNow() + 3 * 36e5;
assert.equal((await req("/api/s/catalog", { headers: A })).status, 401, "token hết hạn sau 2 giờ");
Date.now = realNow;
console.log("ok   trang công khai: CORS, token, hết hạn, chặn token giả");

// ---- bỏ khỏi 0001 thì ảnh bị dọn
r = await (await runner("/api/runner/sens", { videos: { x2: sens.x2 } })).json();
assert.equal(store.has("sth:x1"), false, "ảnh phim không còn 0001 bị xóa");
assert.equal((await req("/api/s/catalog", { headers: A })).status, 200);
assert.deepEqual(Object.keys((await (await req("/api/library", { headers: { cookie } })).json()).videos).sort(), ["pub1", "x2"]);
console.log("ok   dọn ảnh khi phim rời 0001");

// ---- thêm phim 0001: ID ngẫu nhiên
const add = (category, title) => req("/api/movies", { method: "POST", headers: { cookie, origin: DASH }, body: { drive_url: "https://drive.google.com/file/d/ABCDEFGHIJKLMNOPQRSTUV/view", title, category, mode: "auto" } });
dispatches.length = 0;
let a = await (await add("sensitive", "Ten Phim Rat Rieng")).json();
assert.match(a.ids[0], /^x[0-9a-f]{20}$/, "ID 0001 ngẫu nhiên: " + JSON.stringify(a));
assert.ok(!/rieng|phim/.test(a.ids[0]));
assert.equal(dispatches.at(-1).inputs.video_id, a.ids[0]);
assert.equal(dispatches.at(-1).inputs.title, "Ten Phim Rat Rieng", "tên vẫn truyền riêng làm nhãn");
a = await (await add("normal", "Phim Thuong")).json();
assert.match(a.ids[0], /^phim-thuong-[0-9a-f]{6}$/, "loại khác vẫn dùng ID theo tên");
console.log("ok   ID ngẫu nhiên chỉ cho 0001");
console.log("\nTẤT CẢ ĐẠT");

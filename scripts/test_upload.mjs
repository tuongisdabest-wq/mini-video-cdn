// Thử API tải file từ điện thoại trong dashboard/worker.js với GitHub giả.
// Chạy: node --no-warnings scripts/test_upload.mjs
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "../dashboard/worker.js"), "utf8").replace(/^import PAGE .*$/m, 'const PAGE = "";');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "up-"));
fs.writeFileSync(path.join(tmp, "w.mjs"), src);
const worker = (await import(pathToFileURL(path.join(tmp, "w.mjs")))).default;

const assets = [], runs = [];
let next = 1;
const reply = (v, status = 200) => new Response(JSON.stringify(v), { status });
globalThis.fetch = async (url, init = {}) => {
  const u = new URL(url);
  if (u.pathname.endsWith("/releases/tags/source")) return reply({ id: 7 });
  if (u.hostname === "uploads.github.com") {
    const data = await new Response(init.body).arrayBuffer();
    assets.push({ id: next++, name: u.searchParams.get("name"), size: data.byteLength, state: "uploaded" });
    return reply({}, 201);
  }
  if (init.method === "GET" && u.pathname.endsWith("/releases/7/assets")) return reply(assets);
  if (init.method === "DELETE") { assets.splice(assets.findIndex((a) => a.id === +u.pathname.split("/").pop()), 1); return new Response(null, { status: 204 }); }
  if (u.pathname.endsWith("/dispatches")) { runs.push(JSON.parse(init.body)); return new Response(null, { status: 204 }); }
  throw new Error("GitHub giả không biết " + url);
};
const env = { ADMIN_PASSWORD: "password-thu", GH_TOKEN: "t", GH_REPO: "o/r" };
let cookie = "";
const call = async (p, { body, raw, origin = "https://x", auth = true } = {}) => {
  const headers = { origin, ...(auth ? { cookie } : {}), ...(raw ? { "content-length": String(raw.length) } : {}) };
  const r = await worker.fetch(new Request("https://x" + p, { method: body || raw ? "POST" : "GET", headers, body: raw || (body && JSON.stringify(body)) }), env);
  return { status: r.status, headers: r.headers, ...(await r.json()) };
};
cookie = (await call("/api/login", { body: { password: "password-thu" } })).headers.get("set-cookie").split(";")[0];

const id = "ky-niem-lop-a1b2c3", part = (n) => `/api/upload/part?id=${id}&n=${n}`;
assert.equal((await call(part(1), { raw: new Uint8Array(5), auth: false })).status, 401);
assert.equal((await call(part(1), { raw: new Uint8Array(5), origin: "https://khac" })).status, 403);
assert.equal((await call("/api/upload/part?id=../x&n=1", { raw: new Uint8Array(5) })).status, 400);
assert.equal((await call(part(1000), { raw: new Uint8Array(5) })).status, 400);
assert.equal((await call(part(1), { raw: new Uint8Array(5) })).status, 200);
const done = { id, parts: 2, size: 8, title: "Kỷ niệm lớp", category: "normal", mode: "auto" };
assert.equal((await call("/api/upload/done", { body: done })).status, 409, "thiếu phần 2");
await call(part(2), { raw: new Uint8Array(3) });
await call(part(2), { raw: new Uint8Array(3) });   // gửi lại không tạo bản trùng
assert.deepEqual((await call(`/api/upload/status?id=${id}`)).parts, [{ n: 1, size: 5 }, { n: 2, size: 3 }]);
assert.equal((await call("/api/upload/done", { body: { ...done, category: "sensitive" } })).status, 400, "0001 phải dùng mã x...");
assert.equal((await call("/api/upload/done", { body: done })).status, 200);
assert.equal(runs[0].inputs.source_file, `${id}.part001`);
assert.equal(runs[0].inputs.video_id, id);
await call("/api/upload/cancel", { body: { id } });
assert.equal(assets.length, 0);
const sid = "x0123456789abcdef0123";
await call(`/api/upload/part?id=${sid}&n=1`, { raw: new Uint8Array(4) });
assert.equal((await call("/api/upload/done", { body: { ...done, id: sid, parts: 1, size: 4, category: "sensitive" } })).status, 200);
assert.equal(runs[1].inputs.video_id, sid);
// có D1: gửi lại "done" không tạo job thứ hai, kể cả khi các phần đã bị job dọn
const db = new DatabaseSync(":memory:");
env.DB = { prepare: (sql) => { let args = []; const s = {
  bind: (...a) => ((args = a), s),
  run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...args).changes) } }),
  first: async () => db.prepare(sql).get(...args) ?? null,
}; return s; } };
const id2 = "phim-moi-0f0f0f", done2 = { ...done, id: id2, parts: 1, size: 4 };
await call(`/api/upload/part?id=${id2}&n=1`, { raw: new Uint8Array(4) });
const before = runs.length;
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init) => String(url).endsWith("/dispatches") ? reply({ message: "hong" }, 500) : realFetch(url, init);
assert.equal((await call("/api/upload/done", { body: done2 })).status, 502, "GitHub lỗi khi tạo job");
globalThis.fetch = realFetch;
assert.equal((await call("/api/upload/done", { body: done2 })).status, 200, "lỗi rồi thì gửi lại được");
assets.length = 0;
assert.equal((await call("/api/upload/done", { body: done2 })).status, 200);
assert.equal(runs.length, before + 1, "không tạo job trùng");
assert.equal((await call(`/api/upload/status?id=${id2}`)).done, true);
console.log("test_upload: OK");

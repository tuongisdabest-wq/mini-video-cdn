// Worker: gửi cookie cần đăng nhập, runner lấy bằng mật khẩu, xóa sau khi dùng, lệnh chạy chỉ mang mã.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "../dashboard/worker.js"), "utf8").replace(/^import PAGE from .*$/m, 'const PAGE = "";');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ck-"));
fs.writeFileSync(path.join(tmp, "w.mjs"), src);
const worker = (await import(pathToFileURL(path.join(tmp, "w.mjs")))).default;

const kv = new Map(), sent = [];
const env = {
  ADMIN_PASSWORD: "mat-khau-thu-123456", GH_TOKEN: "t", GH_REPO: "a/b",
  PIKPAK: { get: async (k) => kv.get(k) ?? null, put: async (k, v) => void kv.set(k, v), delete: async (k) => void kv.delete(k) },
};
globalThis.fetch = async (url, o) => { sent.push(JSON.parse(o.body)); return new Response("", { status: 200 }); };
const O = "https://d.example";
const call = (path, { method = "GET", body, headers = {} } = {}) =>
  worker.fetch(new Request(O + path, { method, body: body && JSON.stringify(body), headers: { origin: O, ...headers } }), env);

assert.equal((await call("/api/srccookie", { method: "POST", body: {} })).status, 401);
const login = await call("/api/login", { method: "POST", body: { password: env.ADMIN_PASSWORD } });
const cookie = login.headers.get("set-cookie").split(";")[0];
const auth = (b) => ({ method: "POST", body: b, headers: { cookie } });
const { key } = await (await call("/api/srccookie", auth({ jar: [{ host: "x.com", cookie: "sid=SECRET123" }], ua: "UA" }))).json();
assert.match(key, /^[a-f0-9]{32}$/);
const r = await call("/api/movies", auth({ type: "single", links: ["https://x.com/v.m3u8"], referers: ["https://x.com/p"], title: "Thử", category: "normal", mode: "auto", on_reencode: "auto", cookie_key: key }));
assert.equal(r.status, 200, await r.clone().text());
assert.ok(sent[0].inputs.source_url.endsWith(` ck:${key}`));
assert.ok(!JSON.stringify(sent).includes("SECRET123"));
assert.equal((await call(`/api/runner/cookie?key=${key}`)).status, 401);
const bearer = { headers: { authorization: `Bearer ${env.ADMIN_PASSWORD}` } };
assert.equal((await (await call(`/api/runner/cookie?key=${key}`, bearer)).json()).jar[0].cookie, "sid=SECRET123");
await call(`/api/runner/cookie?key=${key}&done=1`, bearer);
assert.equal((await call(`/api/runner/cookie?key=${key}`, bearer)).status, 404);
const h = await (await call("/api/srccookie", auth({ jar: [{ host: "x.com", cookie: "", headers: { Authorization: "Bearer T0KEN", Host: "evil", "x-a": "1\r\n2" } }] }))).json();
const got = (await (await call(`/api/runner/cookie?key=${h.key}`, bearer)).json()).jar[0];
assert.deepEqual(got.headers, { Authorization: "Bearer T0KEN" });
console.log("OK");

// Thử bản dịch chờ duyệt trong dashboard/worker.js: KV giả, GitHub giả.
// Chạy: node --no-warnings scripts/test_draft.mjs
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "../dashboard/worker.js"), "utf8").replace(/^import PAGE from .*$/m, 'const PAGE = "";');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "draft-"));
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
  if (url.endsWith("master.m3u8")) return new Response('#EXTM3U\n#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="Cũ",LANGUAGE="vi",URI="subtitles/vi/index.m3u8"\n');
  if (url.includes("autosub.yml/runs")) return new Response(JSON.stringify({ workflow_runs: [] }));
  throw new Error("fetch bất ngờ: " + url);
};

const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4]);
const req = (p, { method = "GET", headers = {}, body, raw } = {}) =>
  worker.fetch(new Request(DASH + p, { method, headers, body: raw ?? (body === undefined ? undefined : JSON.stringify(body)) }), env);
const login = await req("/api/login", { method: "POST", headers: { origin: DASH, "content-type": "application/json" }, body: { password: env.ADMIN_PASSWORD } });
const h = { origin: DASH, "content-type": "application/json", cookie: login.headers.get("set-cookie").split(";")[0] };
const post = (p, body) => req(p, { method: "POST", headers: h, body });
const get = async (p) => (await req(p, { headers: h })).json();

assert.equal((await req("/api/draft?id=pub1")).status, 401, "chưa đăng nhập không đọc được lời thoại");
assert.equal((await post("/api/autosub", { id: "pub1", model: "bay-ba", note: "xưng ông tui", remove: ["subtitles/vi", "../x"] })).status, 200);
assert.deepEqual(dispatches[0].inputs, { video_id: "pub1", title: "Phim thuong", model: "auto" }, "ghi chú không đi qua input workflow");
assert.deepEqual(await get("/api/draftreq?id=pub1"), { note: "xưng ông tui", remove: ["subtitles/vi"], auto: false, raw: false });
assert.equal((await get("/api/draft?id=pub1")).draft, null);
assert.equal((await post("/api/draft", { id: "pub1", rows: [] })).status, 400);
assert.equal((await post("/api/draft", { id: "pub1", language: "ja", model: "Helium", round: 2, rows: [[1, 2.5, "ねえ", "Ê mày"]] })).status, 200);
assert.equal((await get("/api/drafts")).drafts[0].id, "pub1");
assert.equal(dispatches.length, 1, "lưu nháp không deploy");
assert.equal((await post("/api/draft/apply", { id: "pub1", remove: ["subtitles/vi", "subtitles/khong-co"] })).status, 200);
const ops = JSON.parse(dispatches[1].inputs.sub_ops);
assert.deepEqual(ops.remove, ["subtitles/vi"]);
assert.equal(ops.add[0].name, "Tiếng Việt (Helium, lần 2)");
const file = JSON.parse(store.get("subfile:" + ops.add[0].key));
assert.equal(Buffer.from(file.data, "base64").toString("utf8"), "1\n00:00:01,000 --> 00:00:02,500\nÊ mày\n");
assert.equal((await post("/api/draft/apply", { id: "pub1" })).status, 404, "không gắn hai lần");
assert.equal((await post("/api/autosub", { id: "pub1", model: "groq" })).status, 200);
assert.equal(dispatches.at(-1).inputs.model, "groq");
assert.equal((await post("/api/draft", { id: "pub1", language: "ja", used: "Helium 1 · Groq 1", rows: [[1, 2, "a", "một", 0], [3, 4, "b", "bịa", 1]] })).status, 200);
assert.equal((await get("/api/draft?id=pub1")).draft.used, "Helium 1 · Groq 1");
assert.equal((await post("/api/draft/apply", { id: "pub1", drop: [0, 1] })).status, 400, "bỏ hết thì không gắn");
assert.equal((await post("/api/draft/apply", { id: "pub1", drop: [1] })).status, 200);
const last = JSON.parse(dispatches.at(-1).inputs.sub_ops).add[0].key;
assert.equal(Buffer.from(JSON.parse(store.get("subfile:" + last)).data, "base64").toString("utf8"), "1\n00:00:01,000 --> 00:00:02,000\nmột\n");
assert.equal((await post("/api/autosub", { id: "pub1", raw: true, auto: true })).status, 200);
assert.deepEqual(await get("/api/draftreq?id=pub1"), { note: "", remove: [], auto: false, raw: true });
assert.equal((await post("/api/draft", { id: "pub1", language: "ja", raw: true, rows: [[1, 2, "a", "a", 0]] })).status, 200);
const rawDraft = (await get("/api/draft?id=pub1")).draft;
assert.deepEqual([rawDraft.raw, rawDraft.round], [true, 0]);
const before = dispatches.length;
assert.equal((await post("/api/draft/apply", { id: "pub1" })).status, 400, "sub gốc không được gắn như bản dịch");
assert.equal(dispatches.length, before);
const { draftSrt } = await import(pathToFileURL(path.join(tmp, "w.mjs")));
assert.ok(draftSrt([[0, 1, "", "- a\n- b"]]).includes("- a\n- b\n"), "hai người hai dòng");
assert.equal((await post("/api/autosub", { id: "pub1", raw: true, speakers: 3 })).status, 200);
assert.equal((await get("/api/draftreq?id=pub1")).speakers, 3);
console.log("OK draft");

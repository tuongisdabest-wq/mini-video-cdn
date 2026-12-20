// Thử bộ điều phối D1 trong dashboard/worker.js với D1 giả (node:sqlite) và GitHub giả.
// Chạy: node --no-warnings scripts/test_coord.mjs   (Node 22+)
import { DatabaseSync } from "node:sqlite";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "../dashboard/worker.js"), "utf8").replace(/^import PAGE from .*$/m, 'const PAGE = "";');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "coord-"));
fs.writeFileSync(path.join(tmp, "w.mjs"), src);
const worker = (await import(pathToFileURL(path.join(tmp, "w.mjs")))).default;

const sqlite = new DatabaseSync(":memory:");
const stmt = (sql, args = []) => ({
  bind: (...a) => stmt(sql, a),
  run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
  all: async () => ({ results: sqlite.prepare(sql).all(...args).map((r) => ({ ...r })) }),
  first: async () => { const r = sqlite.prepare(sql).get(...args); return r ? { ...r } : null; },
});
const DB = { prepare: (sql) => stmt(sql), batch: async (list) => { const out = []; for (const s of list) out.push(await s.run()); return out; } };

const dispatches = [];
globalThis.fetch = async (url, init) => { dispatches.push({ url: String(url), body: JSON.parse(init.body) }); return new Response(null, { status: 204 }); };
const env = { ADMIN_PASSWORD: "pw", GH_TOKEN: "t", GH_REPO: "o/r", DB };
const call = async (body) => {
  const r = await worker.fetch(new Request("https://x/api/runner/coord", { method: "POST", headers: { authorization: "Bearer pw", "content-type": "application/json" }, body: JSON.stringify(body) }), env);
  return { status: r.status, ...(await r.json()) };
};
const it = (id, extra = {}) => ({ id, ver: "1-1", size: 10, new: 100, new_files: 5, ...extra });

// ready + claim nguyên tử
await call({ op: "ready", items: [it("a"), it("b")] });
let r = await call({ op: "claim", owner: "run1", items: [it("a"), it("b")] });
assert.deepEqual(r.granted.map((x) => x.id).sort(), ["a", "b"]);
r = await call({ op: "claim", owner: "run2", items: [it("a"), it("b"), it("c")] });
assert.deepEqual(r.granted.map((x) => x.id), ["c"], "run2 chỉ nhận phim chưa ai nhận (c chưa có trong D1 vẫn được tạo rồi nhận)");
// owner cũ gọi lại vẫn nhận đủ
r = await call({ op: "claim", owner: "run1", items: [it("a")] });
assert.deepEqual(r.granted.map((x) => x.id), ["a"]);
// nhả về hàng chờ rồi người khác nhận được
await call({ op: "unclaim", owner: "run1" });
r = await call({ op: "claim", owner: "run2", items: [it("a"), it("b")] });
assert.deepEqual(r.granted.map((x) => x.id).sort(), ["a", "b", "c"].filter((x) => x !== "c").sort());
// claim hết hạn thì người khác lấy được
sqlite.prepare("UPDATE films SET claim_until = 1 WHERE video_id = 'a'").run();
r = await call({ op: "claim", owner: "run3", items: [it("a")] });
assert.deepEqual(r.granted.map((x) => x.id), ["a"]);
// done: đã đăng thì không nhận lại
await call({ op: "done", owner: "run3", items: [it("a")], site: 2 });
r = await call({ op: "claim", owner: "run9", items: [it("a")] });
assert.deepEqual(r.granted, []);
await call({ op: "ready", items: [it("a", { size: 999 })] });   // ready lặp lại không kéo phim đã đăng về hàng chờ
assert.equal(sqlite.prepare("SELECT status FROM films WHERE video_id='a'").get().status, "deployed");

// khóa site
r = await call({ op: "lock", owner: "r1", site: 1 });
assert.equal(r.granted, true);
r = await call({ op: "lock", owner: "r2", site: 1 });
assert.equal(r.granted, false); assert.equal(r.holder, "r1");
r = await call({ op: "lock", owner: "r2", site: 2 });
assert.equal(r.granted, true, "site khác khóa riêng, chạy song song được");
r = await call({ op: "lock", owner: "r1", site: 1 });
assert.equal(r.granted, true, "cùng owner = gia hạn");
await call({ op: "unlock", owner: "r2", site: 1 });   // người không giữ khóa không nhả được
r = await call({ op: "lock", owner: "r2", site: 1 });
assert.equal(r.granted, false);
await call({ op: "unlock", owner: "r1", site: 1 });
r = await call({ op: "lock", owner: "r2", site: 1 });
assert.equal(r.granted, true);
sqlite.prepare("UPDATE site_locks SET until = 1 WHERE site = 1").run();   // khóa hết hạn thì người khác lấy được
r = await call({ op: "lock", owner: "r3", site: 1 });
assert.equal(r.granted, true);

// op locks: site đang bị lần deploy KHÁC giữ khóa (không tính khóa của chính mình, bỏ khóa hết hạn)
const lockedBy = async (o) => (await call({ op: "locks", owner: o })).locks.map((x) => x.site).sort();
assert.deepEqual(await lockedBy("r3"), [2], "r3 giữ site 1, chỉ thấy site 2 của r2");
assert.deepEqual(await lockedBy("r2"), [1]);
assert.deepEqual(await lockedBy("r9"), [1, 2]);
sqlite.prepare("UPDATE site_locks SET until = 1 WHERE site = 2").run();
assert.deepEqual(await lockedBy("r9"), [1], "khóa hết hạn không tính là bận");
await call({ op: "unlock", owner: "r3", site: 1 });
assert.deepEqual(await lockedBy("r9"), [], "đã nhả thì rảnh");

// tự đăng phần dư
r = await call({ op: "leftover", batch_id: "55", progress: false });
assert.equal(r.dispatched, false); assert.equal(dispatches.length, 0);
for (let i = 0; i < 6; i++) { r = await call({ op: "leftover", batch_id: "55", progress: true }); assert.equal(r.dispatched, true); }
assert.equal(dispatches.length, 6);
assert.deepEqual(dispatches[0].body.inputs, { action: "release", batch_id: "55" });
r = await call({ op: "leftover", batch_id: "55", progress: true });
assert.equal(r.dispatched, false, "tối đa 6 lần mỗi đợt");
assert.equal(dispatches.length, 6);

// xác thực + đầu vào xấu
let bad = await worker.fetch(new Request("https://x/api/runner/coord", { method: "POST", headers: { authorization: "Bearer sai" }, body: "{}" }), env);
assert.equal(bad.status, 401);
assert.equal((await call({ op: "claim", owner: "x y", items: [] })).status, 400);
assert.equal((await call({ op: "xoa" })).status, 400);
console.log("test_coord: OK");

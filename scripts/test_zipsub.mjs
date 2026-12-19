// Thử đọc zip + ghép tên file với số tập của "Gắn sub từ zip" (dashboard/app.html).
// Chạy: node --no-warnings scripts/test_zipsub.mjs   (Node 22+, cần python3 để tạo zip mẫu)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const html = fs.readFileSync(path.join(here, "../dashboard/app.html"), "utf8");
const blocks = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/g)].map((m) => m[1]).filter((b) => b.trim());
blocks.forEach((b) => new Function(b));   // cú pháp mọi khối script của trang phải hợp lệ (không chạy)
const script = blocks.find((b) => b.includes("zipsub:begin"));
const zip = /\/\*zipsub:begin\*\/([\s\S]*?)\/\*zipsub:end\*\//.exec(script)[1];
const mg = /function mgNum\(text\)\{[\s\S]*?\n(?=function mgInfo)/.exec(script)[0];
const epSort = /const epSort=.*;/.exec(script)[0];
const { zipRead, zipMatch } = new Function(`${epSort}\n${mg}\n${zip}\nreturn {zipRead,zipMatch}`)();

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "zipsub-"));
const mk = (name, files, method) => {
  const f = path.join(tmp, name);
  execFileSync("python3", ["-I", "-c", `
import zipfile, sys, json
files, method, out = json.loads(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED if method else zipfile.ZIP_STORED) as z:
    for n, c in files.items(): z.writestr(n, c)
`, JSON.stringify(files), String(method), f]);
  return new Uint8Array(fs.readFileSync(f));
};
const films = [1, 2, 3].map((e) => ({ id: `phim-${e}`, season: 1, episode: e, title: `Tập ${e}` }));

// nén deflate và lưu thẳng, tên tiếng Việt, rác macOS, thư mục, file không phải sub
for (const method of [1, 0]) {
  const buf = mk(`a${method}.zip`, {
    "Phim.S01E01.vi.srt": "1\n00:00:01,000 --> 00:00:02,000\nXin chào\n",
    "Tập 2.vtt": "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHai\n",
    "03.srt": "ba",
    "__MACOSX/._03.srt": "rác", "ghi chu.txt": "x", "thu muc/": "",
    "Phim.S01E09.srt": "không có tập 9", "readme.srt": "không số tập",
    "Phim.S01E01.en.srt": "trùng tập 1",
  }, method);
  const entries = await zipRead(buf);
  assert.equal(entries.length, 6, "bỏ __MACOSX, .txt, thư mục");
  assert.equal(new TextDecoder().decode(await entries.find((e) => e.name == "Tập 2.vtt").read()).includes("WEBVTT"), true, "giải nén đúng nội dung");
  const r = zipMatch(entries, films);
  assert.deepEqual(r.ok.map((m) => m.f.id), ["phim-1", "phim-2", "phim-3"]);
  assert.deepEqual(r.skip.map((m) => m.why.split(" ")[0]).sort(), ["bộ", "không", "trùng"].sort());
  assert.ok(r.skip.some((m) => m.name == "Phim.S01E09.srt" && /chưa có S1 tập 9/.test(m.why)));
}
// nhiều season mà zip không ghi season: bỏ qua, không đoán bừa; ghi season ở thư mục thì nhận
const multi = [...films, { id: "phim-s2e1", season: 2, episode: 1, title: "S2" }];
let r = zipMatch([{ name: "05.srt", data: new Uint8Array(1) }, { name: "1.srt", data: new Uint8Array(1) }], multi);
assert.equal(r.ok.length, 0); assert.match(r.skip[0].why, /nhiều season/);
r = zipMatch([{ name: "Season 2/E01.srt", data: new Uint8Array(1) }], multi);
assert.deepEqual(r.ok.map((m) => m.f.id), ["phim-s2e1"]);
// quá 50 tập một lần
const many = Array.from({ length: 60 }, (_, i) => ({ id: `p${i + 1}`, season: 1, episode: i + 1 }));
r = zipMatch(many.map((f) => ({ name: `Tap ${f.episode}.srt`, data: new Uint8Array(1) })), many);
assert.equal(r.ok.length, 50); assert.equal(r.skip.length, 10);
// zip hỏng, có mật khẩu
await assert.rejects(zipRead(new Uint8Array(100)), /zip/i);
const enc = mk("e.zip", { "a.srt": "x" }, 1); enc[6] |= 1; /* cờ mã hóa ở local header không đủ: sửa ở central dir */
const cd = enc.lastIndexOf(0x50); let p = -1; for (let i = enc.length - 22; i >= 0; i--) if (enc[i] == 0x50 && enc[i + 1] == 0x4b && enc[i + 2] == 1 && enc[i + 3] == 2) { p = i; break; }
enc[p + 8] |= 1;
await assert.rejects(zipRead(enc), /mật khẩu/);
console.log("test_zipsub: OK");

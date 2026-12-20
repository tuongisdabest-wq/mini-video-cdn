// Thử mgPair + subLang của dashboard (dashboard/app.html): chỉ ghép sub Việt/Anh, không trần 12 sub/video,
// tách "bị lọc do ngôn ngữ" khỏi "không ghép được", và khớp kết quả của scripts/sublang.py.
// Chạy: node --no-warnings scripts/test_sublang.mjs   (Node 22+, cần python3)
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const html = fs.readFileSync(path.join(here, "../dashboard/app.html"), "utf8");
const blocks = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/g)].map((m) => m[1]).filter((b) => b.trim());
const script = blocks.find((b) => b.includes("sublang:begin"));
const sl = /\/\*sublang:begin\*\/([\s\S]*?)\/\*sublang:end\*\//.exec(script)[1];
const esc = (s) => String(s ?? "");
const mgSrc = /function mgNum\(text\)\{[\s\S]*?\n(?=function mgInfo)/.exec(script)[0];
const pairSrc = /const mgStem=.*\n/.exec(script)[0] + /const isSub=.*\n/.exec(script)[0]
  + /function mgInfo\(path\)\{[\s\S]*?\n(?=\/\*sublang:begin\*\/)/.exec(script)[0]
  + /function mgPair\(g\)\{[\s\S]*?\n(?=const mgHas)/.exec(script)[0];
const { subLang, mgPair, mgInfo } = new Function("esc", `${mgSrc}\n${sl}\n${pairSrc}\nreturn {subLang,mgPair,mgInfo}`)(esc);

// 1) khớp với Python trên cùng danh sách đường dẫn
const paths = ["Subs/2_English.srt", "Subs/10_Vietnamese.srt", "Show.S01E01.vie.srt", "Movie.en.srt", "Movie.2020.English.SDH.srt",
  "Subs/Vietnamese/ep01.srt", "Subs/en/ep01.srt", "vi.srt", "Subs/9_Danish.srt", "Movie_jpn.srt", "Rocky VI.srt",
  "English.Teacher.S01E01.srt", "Subs/Show/ep1.srt", "The French Connection English.srt", "Movie.forced.vi.srt"];
const py = JSON.parse(execFileSync("python3", ["-I", "-c", `
import sys, json
sys.path.insert(0, ${JSON.stringify(here)})
import sublang
print(json.dumps([sublang.from_path(p)[0] for p in json.loads(sys.argv[1])]))`, JSON.stringify(paths)]).toString());
paths.forEach((p, i) => assert.equal(subLang(p).code ?? null, py[i], `JS và Python khác nhau ở ${p}`));
assert.deepEqual(subLang("Subs/9_Danish.srt"), { why: "lang", name: "Danish" });
assert.deepEqual(subLang("Subs/Show/ep1.srt"), { why: "unknown" });

// 2) mgPair: phim bộ 3 tập, mỗi tập 15 sub Việt/Anh (> 12) + Danish/Japanese + file mơ hồ + sub tập không có
const files = [];
let i = 0;
const add = (p, video) => files.push({ i: i++, path: p, size: 1000, video });
for (let e = 1; e <= 3; e++) add(`Show/Show.S01E0${e}.1080p.mkv`, true);
for (let e = 1; e <= 3; e++) {
  for (let k = 0; k < 8; k++) add(`Show/Subs/Show.S01E0${e}/${k}_Vietnamese.srt`, false);
  for (let k = 0; k < 7; k++) add(`Show/Subs/Show.S01E0${e}/${k + 20}_English.srt`, false);
  add(`Show/Subs/Show.S01E0${e}/9_Danish.srt`, false);
  add(`Show/Subs/Show.S01E0${e}/3_Japanese.srt`, false);
}
add("Show/Subs/Show.S01E09/2_English.srt", false);   // tập 9 không có video: phải vào 'lost'
add("Show/Subs/misc/notes.srt", false);               // không rõ ngôn ngữ
const g = { list: { files }, ep: {} };
files.filter((f) => f.video).forEach((f) => (g.ep[f.i] = mgInfo(f.path)));
const { out, lost, cut, unk } = mgPair(g);
for (const v of files.filter((f) => f.video)) assert.equal(out.get(v.i).length, 15, "mỗi tập phải giữ đủ 15 sub Việt/Anh (không trần 12)");
const first = out.get(0);
assert.ok(first.slice(0, 8).every((f) => /Vietnamese/.test(f.path)) && first.slice(8).every((f) => /English/.test(f.path)), "Việt đứng trước Anh");
assert.equal(cut.length, 6, "Danish + Japanese của 3 tập bị lọc do ngôn ngữ");
assert.ok(cut.every((c) => ["Danish", "Japanese"].includes(c.name)));
assert.deepEqual(lost.map((f) => f.path), ["Show/Subs/Show.S01E09/2_English.srt"], "'không ghép được' chỉ gồm sub Việt/Anh thật sự không có tập");
assert.deepEqual(unk.map((c) => c.f.path), ["Show/Subs/misc/notes.srt"], "tên mơ hồ: bỏ qua, không tính là lỗi ghép");
assert.ok(!cut.some((c) => lost.includes(c.f)) && !unk.some((c) => lost.includes(c.f)), "hai loại thông báo không lẫn nhau");
console.log("test_sublang.mjs: OK");

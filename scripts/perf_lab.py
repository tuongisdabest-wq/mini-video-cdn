#!/usr/bin/env python3
"""Bộ đo hiệu năng MỘT LẦN CHẠY cho kế hoạch tăng tốc pipeline (workflow perf-lab.yml). KHÔNG đụng pipeline chính.

  --job J gh  [--mb 250] [--streams 1,2,4,8,16]   upload/tải song song release GitHub từ một máy
  --job J cf                                     upload song song Cloudflare Pages (nhiều cỡ nhóm x số luồng), deploy manifest lớn,
                                                 độ trễ phát công khai, tải công khai, mở đầu thử giữ file chưa deploy
  --job J coord                                  độ trễ gọi D1 (op locks, chỉ đọc)
  --job J enc [--static PATH] [--secs 40]        tốc độ giải mã HEVC 10-bit + x264 các preset, 1 tiến trình so với nhiều tiến trình
  --job J audio [--secs 600]                     mã hóa tiếng AAC: 1 tiến trình so với nhiều tiến trình
  --job J fleet-prod [--n 19] [--mb 330]         máy "encode" đẩy n đoạn lên release cùng lúc
  --job J fleet-work --idx I [--mb 330]          máy "bchunks": chờ đoạn xuất hiện, tải, rồi đẩy 150 MB mảnh lên Cloudflare
  --job J torrent [--secs 60]                    aria2 so với libtorrent (tuần tự / hiếm nhất) + thử cắt file tải dở (biến MAGNET)
  --job J timeit NAME -- lệnh...                 đo giây của một lệnh;  lap NAME T0 = giây từ mốc T0 (epoch)
  --job J summary --inp DIR                      gộp kết quả, độ trễ khởi động job (API), kiểm tra giữ file Cloudflare, dọn release

Kết quả: mỗi lệnh ghi dòng 'RESULT' vào log, bảng vào Job Summary, và perf-out/<job>.json."""
import argparse, base64, json, os, random, shutil, statistics, subprocess, sys, threading, time, urllib.error, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pagesdeploy as pd

OUT = Path(os.environ.get("PERF_OUT") or "perf-out")
TAG = "perf-lab"
RUN = os.environ.get("GITHUB_RUN_ID", "0")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
GH_BASE = os.environ.get("PERF_GH_BASE", "https://github.com")
SCHEME = os.environ.get("PERF_SCHEME", "https")
UA = {"User-Agent": "vcdn-perf/1"}
JOB = "job"
R = {}


# ----------------------------------------------------------------------------- ghi kết quả
def rec(name, **kv):
    kv = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in kv.items()}
    R[name] = kv
    print("RESULT", JOB, name, json.dumps(kv, ensure_ascii=False), flush=True)
    if s := os.environ.get("GITHUB_STEP_SUMMARY"):
        show = {k: v for k, v in kv.items() if not k.startswith("t_") and k != "done_epochs"}
        with open(s, "a", encoding="utf-8") as f:
            f.write(f"- **{JOB} / {name}**: " + ", ".join(f"{k}={v}" for k, v in show.items()) + "\n")
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"{JOB}.json"
    old = json.loads(f.read_text()) if f.exists() else {}
    old.update({name: kv})
    f.write_text(json.dumps(old, ensure_ascii=False, indent=1))


def mbps(nbytes, secs):
    return nbytes / 1e6 / max(secs, 1e-6)


def pmap(fn, items, workers):
    with ThreadPoolExecutor(max(1, workers)) as ex:
        return list(ex.map(fn, items))


def gh(*a, check=True):
    return subprocess.run(["gh", *a], capture_output=True, text=True, check=check)


def ensure_rel():
    if gh("release", "view", TAG, check=False).returncode:
        gh("release", "create", TAG, "--prerelease", "--notes", "Do hieu nang (tu xoa)", check=False)


def rand_file(path, mb):
    with open(path, "wb") as f:
        for _ in range(mb):
            f.write(os.urandom(1 << 20))


# ----------------------------------------------------------------------------- 1. release GitHub
def cmd_gh(a):
    ensure_rel()
    d = Path("perf-gh")
    d.mkdir(exist_ok=True)
    base = d / "base.bin"
    rand_file(base, a.mb)
    nb = a.mb << 20
    streams = [int(x) for x in a.streams.split(",")]
    names = {}
    for n in streams:
        files = []
        for i in range(n):
            p = d / f"{RUN}-up{n}-{i}.bin"
            p.unlink(missing_ok=True)
            os.link(base, p)
            files.append(p)

        def up(p):
            t = time.time()
            r = gh("release", "upload", TAG, str(p), "--clobber", check=False)
            return time.time() - t, r.returncode

        t0 = time.time()
        rs = pmap(up, files, n)
        wall = time.time() - t0
        ok = [x[0] for x in rs if x[1] == 0]
        rec(f"upload x{n}", file_mb=a.mb, agg_mbps=mbps(nb * len(ok), wall), per_stream_mbps=mbps(nb, statistics.median(ok)) if ok else 0,
            wall_s=wall, fails=n - len(ok))
        names[n] = [p.name for p in files]
        if n != streams[-1]:
            pmap(lambda x: gh("release", "delete-asset", TAG, x, "-y", check=False), names[n], 8)
    for n in [x for x in (1, 4, 8, 16) if x <= streams[-1]]:
        dd = d / f"dl{n}"
        shutil.rmtree(dd, ignore_errors=True)
        dd.mkdir()
        t0 = time.time()
        rs = pmap(lambda x: gh("release", "download", TAG, "-p", x, "-D", str(dd), "--clobber", check=False).returncode,
                  names[streams[-1]][:n], n)
        wall = time.time() - t0
        got = sum(1 for _ in dd.iterdir())
        rec(f"download x{n}", file_mb=a.mb, agg_mbps=mbps(nb * got, wall), wall_s=wall, fails=n - got)
    pmap(lambda x: gh("release", "delete-asset", TAG, x, "-y", check=False), names[streams[-1]], 8)


# ----------------------------------------------------------------------------- 2. Cloudflare Pages
def cf_env():
    return os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_API_TOKEN"], os.environ["PROJ"]


def ensure_project(acct, tok, proj):
    try:
        pd.call("POST", f"{pd.API}/accounts/{acct}/pages/projects", tok, {"name": proj, "production_branch": "main"})
    except RuntimeError as e:   # đã có thì bỏ qua
        print("project:", str(e)[:160])


def make_set(d, count, size, tag):
    d.mkdir(parents=True, exist_ok=True)
    items = []
    for i in range(count):
        p = d / f"{tag}{i}.m4s"
        p.write_bytes(os.urandom(size))
        items.append(p)
    return list(zip(pmap(pd.file_hash, items, 4), items))


def mk_buckets(items, bb, bf):
    cur, size = [], 0
    for h, p in items:
        s = p.stat().st_size
        if cur and (size + s > bb or len(cur) >= bf):
            yield cur
            cur, size = [], 0
        cur.append((h, p))
        size += s
    if cur:
        yield cur


def upload_set(jwt, items, workers, bb, bf=2000):
    st, bks = Counter(), list(mk_buckets(items, bb, bf))

    def put(b):
        data = json.dumps([{"key": h, "value": base64.b64encode(p.read_bytes()).decode(),
                            "metadata": {"contentType": "application/octet-stream"}, "base64": True} for h, p in b]).encode()
        for i in range(6):
            req = urllib.request.Request(f"{pd.API}/pages/assets/upload", data=data, method="POST", headers={
                "Authorization": f"Bearer {jwt}", "Content-Type": "application/json", **UA})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    r.read()
                return
            except urllib.error.HTTPError as e:
                st[f"http{e.code}"] += 1
                if e.code in (429, 500, 502, 503, 504) and i < 5:
                    time.sleep(2 ** i)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                st["net_err"] += 1
                time.sleep(2 ** i)
        raise RuntimeError("upload lỗi sau 6 lần")

    t = time.time()
    pmap(put, bks, min(workers, len(bks)))
    return time.time() - t, dict(st), len(bks)


def upsert(jwt, hashes):
    hs = sorted(set(hashes))
    for i in range(0, len(hs), 5000):
        pd.call("POST", f"{pd.API}/pages/assets/upsert-hashes", jwt, {"hashes": hs[i:i + 5000]})


def wait_visible(url, token, limit=180):
    t = time.time()
    while time.time() - t < limit:
        try:
            req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", **UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                if token in r.read(4096).decode("utf-8", "ignore"):
                    return time.time() - t
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.5)
    return -1.0


def cmd_cf(a):
    acct, tok, proj = cf_env()
    ensure_project(acct, tok, proj)
    d = Path("perf-cf")
    shutil.rmtree(d, ignore_errors=True)
    jwt = pd.upload_token(acct, proj, tok)
    keep = []
    for k, (bmb, w) in enumerate([(40, 4), (40, 8), (40, 16), (10, 16), (10, 32), (5, 32)]):   # (MB mỗi nhóm, số luồng); 40/4 là bản đang chạy
        items = make_set(d / f"b{k}", a.files, 650_000, "s")
        t = time.time()
        miss = pd.check_missing(jwt, [h for h, _ in items])
        tm = time.time() - t
        sec, st, nbk = upload_set(jwt, items, w, bmb << 20)
        rec(f"big 650KB bucket{bmb}MB x{w}", mbps=mbps(sum(p.stat().st_size for _, p in items), sec), secs=sec, buckets=nbk,
            threads_used=min(w, nbk), files=len(items), check_missing_s=tm, missing=len(miss), errors=st)
        keep += items
    for k, (bmb, w) in enumerate([(8, 16), (8, 32)]):   # nhiều file nhỏ như mảnh tiếng 48 KB
        items = make_set(d / f"m{k}", 3000, 48_000, "a")
        sec, st, nbk = upload_set(jwt, items, w, bmb << 20)
        rec(f"small 48KB bucket{bmb}MB x{w}", files_per_s=len(items) / sec, mbps=mbps(48_000 * len(items), sec), secs=sec, buckets=nbk, errors=st)
    fake = [os.urandom(16).hex() for _ in range(15000)]   # hỏi check-missing như manifest 15 nghìn hash (site có phim cũ)
    t = time.time()
    pd.check_missing(jwt, fake)
    rec("check-missing 15000 hash", secs=time.time() - t)
    # hai lần deploy với manifest 11200 đường dẫn (lặp lại hash đã upload) + index.html có dấu riêng
    hs = [(h, p) for h, p in keep]
    manifest = {f"/videos/p/1/video/segment_{i:05d}.m4s": hs[i % len(hs)][0] for i in range(11200)}
    sub = pd.call("GET", f"{pd.API}/accounts/{acct}/pages/projects/{proj}", tok)["subdomain"]
    for label in ("first", "steady"):
        token = f"perf-{RUN}-{label}-{int(time.time())}"
        idx = d / f"index-{label}.html"
        idx.write_text(f"<html>{token}</html>")
        jwt = pd.upload_token(acct, proj, tok)
        h = pd.file_hash(idx)
        upload_set(jwt, [(h, idx)], 1, 1 << 20)
        m = dict(manifest)
        m["/index.html"] = h
        t = time.time()
        upsert(jwt, m.values())
        t_up = time.time() - t
        body, ctype = pd.multipart({"manifest": json.dumps(m), "branch": "main"}, {})
        t = time.time()
        res = pd.call("POST", f"{pd.API}/accounts/{acct}/pages/projects/{proj}/deployments", tok, body, ctype) or {}
        t_dep = time.time() - t
        dep_url = res.get("url", "")
        out = {}
        ths = [threading.Thread(target=lambda n=n, u=u: out.__setitem__(n, wait_visible(u, token))) for n, u in
               (("stable_domain", f"{SCHEME}://{sub}/index.html"), ("deployment_url", f"{dep_url}/index.html" if dep_url else ""))
               if u]
        [x.start() for x in ths]
        [x.join() for x in ths]
        rec(f"deploy {label} (manifest {len(m)} file)", upsert_s=t_up, create_deployment_s=t_dep,
            visible_after_create_s={k: round(v, 1) for k, v in out.items()})
    sample = random.sample(range(11200), 400)   # tải công khai 400 mảnh: giống bước verify nhưng lấy mẫu
    size = {f"/videos/p/1/video/segment_{i:05d}.m4s": hs[i % len(hs)][1].stat().st_size for i in sample}

    def fetch(item, method):
        path, sz = item
        try:
            req = urllib.request.Request(f"{SCHEME}://{sub}{path}", method=method, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                n = len(r.read()) if method == "GET" else sz
            return n == sz
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            return False

    for method in ("GET", "HEAD"):
        t = time.time()
        ok = sum(pmap(lambda it: fetch(it, method), list(size.items()), 48))
        sec = time.time() - t
        rec(f"public {method} 400 file x48", files_per_s=400 / sec, mbps=mbps(sum(size.values()), sec) if method == "GET" else 0, ok=ok, secs=sec)
    # giữ file chưa deploy: upload xong nhưng không deploy, kiểm lại ở cuối lần chạy (job summary)
    r1, r2 = make_set(d / "r1", 30, 650_000, "r"), make_set(d / "r2", 30, 650_000, "q")
    jwt = pd.upload_token(acct, proj, tok)
    upload_set(jwt, r1 + r2, 8, 40 << 20)
    upsert(jwt, [h for h, _ in r2])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "_retention.json").write_text(json.dumps({"proj": proj, "t": time.time(), "plain": [h for h, _ in r1], "upserted": [h for h, _ in r2]}))
    rec("retention", note="đã upload 30 file thường + 30 file có upsert-hashes, không deploy; kiểm lại ở job summary")


def cmd_cfcheck(inp):
    f = next(Path(inp).rglob("_retention.json"), None)
    if not f:
        return
    r = json.loads(f.read_text())
    acct, tok, _ = cf_env()
    jwt = pd.upload_token(acct, r["proj"], tok)
    mp, mu = len(pd.check_missing(jwt, r["plain"])), len(pd.check_missing(jwt, r["upserted"]))
    rec("retention check", age_min=(time.time() - r["t"]) / 60, plain_missing=f"{mp}/{len(r['plain'])}", upserted_missing=f"{mu}/{len(r['upserted'])}")


def cmd_coord(a):
    url, key = os.environ.get("DASH_URL", ""), os.environ.get("DASH_PASSWORD", "")
    if not (url and key):
        return rec("coord", note="thiếu DASH_URL/DASH_PASSWORD, bỏ qua")

    def call(_=0):
        t = time.time()
        req = urllib.request.Request(f"{url.rstrip('/')}/api/runner/coord", data=json.dumps({"op": "locks", "owner": "perf"}).encode(),
                                     headers={"Authorization": f"Bearer {key}", "content-type": "application/json", **UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read()
            return time.time() - t
        except OSError as e:
            return -1.0 if not getattr(e, "code", 0) else -float(e.code)

    first = call()
    ser = [call() for _ in range(15)]
    t = time.time()
    par = pmap(call, range(60), 12)
    wall = time.time() - t
    good = sorted(x for x in ser if x > 0)
    rec("D1 op locks", first_call_s=first, serial_p50_s=statistics.median(good) if good else -1, serial_max_s=max(ser),
        parallel_60calls_x12_wall_s=wall, parallel_errors=sum(1 for x in par if x < 0), req_per_s=60 / wall)


# ----------------------------------------------------------------------------- 3. CPU: x264 và tiếng
def ffrun(cmds):
    t = time.time()
    logs = [open(f"ff{i}.log", "w") for i in range(len(cmds))]
    ps = [subprocess.Popen(c, stdout=subprocess.DEVNULL, stderr=lg) for c, lg in zip(cmds, logs)]
    rcs = [p.wait() for p in ps]
    return time.time() - t, rcs


def base_cmd(ff):
    return [ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]


def cmd_enc(a):
    apt = "ffmpeg"
    sec = a.secs
    frames = round(sec * 24000 / 1001)
    d = Path("perf-enc")
    d.mkdir(exist_ok=True)
    clip = d / "clip.mkv"
    t = time.time()   # nguồn tổng hợp HEVC 10-bit 1080p có nhiễu (nặng hơn hoạt hình thật, nên số fps thấp hơn thật; so sánh tương đối)
    subprocess.run(base_cmd(apt) + ["-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24000/1001", "-vf", "noise=alls=10:allf=t+u,format=yuv420p10le",
                                   "-t", str(sec), "-c:v", "libx265", "-preset", "ultrafast", "-crf", "24",
                                   "-x265-params", "keyint=48:min-keyint=48:log-level=error", str(clip)], check=True)
    rec("tạo clip thử", secs=time.time() - t, frames=frames, mb=clip.stat().st_size / 1e6)
    wall, _ = ffrun([base_cmd(apt) + ["-i", str(clip), "-map", "0:v:0", "-f", "null", "-"]])
    rec("chỉ giải mã HEVC 10-bit", fps=frames / wall, x_realtime=sec / wall)

    def enc(ff, preset, parts, threads):
        cmds, outs = [], []
        for k in range(parts):
            o = d / f"o-{preset}-{parts}-{k}.mp4"
            outs.append(o)
            c = base_cmd(ff) + ["-ss", f"{k * sec / parts:.3f}", "-t", f"{sec / parts:.3f}", "-i", str(clip), "-map", "0:v:0", "-an", "-sn",
                                "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", preset, "-profile:v", "high", "-crf", "20",
                                "-maxrate", "3840k", "-bufsize", "1920k", "-force_key_frames", "expr:gte(t,n_forced*2)", "-sc_threshold", "0",
                                "-fps_mode", "passthrough", "-video_track_timescale", "90000"]
            if threads:
                c += ["-threads", str(threads)]
            cmds.append(c + [str(o)])
        wall, rcs = ffrun(cmds)
        return wall, sum(o.stat().st_size for o in outs if o.exists()), rcs

    tests = [("veryfast (đang dùng) 1 tiến trình", apt, "veryfast", 1, 0), ("superfast 1 tiến trình", apt, "superfast", 1, 0),
             ("ultrafast 1 tiến trình", apt, "ultrafast", 1, 0), ("veryfast 2 tiến trình x 2 luồng", apt, "veryfast", 2, 2),
             ("veryfast 4 tiến trình x 1 luồng", apt, "veryfast", 4, 1)]
    if a.static and Path(a.static).exists():
        tests.insert(1, ("veryfast ffmpeg TĨNH 1 tiến trình", a.static, "veryfast", 1, 0))
    base = None
    for name, ff, preset, parts, th in tests:
        wall, size, rcs = enc(ff, preset, parts, th)
        base = base or wall
        rec(name, fps=frames / wall, x_realtime=sec / wall, so_voi_veryfast_1proc=base / wall, size_mb=size / 1e6, kbps=size * 8 / sec / 1000,
            rc=rcs if any(rcs) else 0)


def cmd_audio(a):
    sec = a.secs
    d = Path("perf-aud")
    d.mkdir(exist_ok=True)
    src = d / "aud.mkv"
    ff = "ffmpeg"
    lay = "pan=5.1|FL=c0|FR=c0|FC=c0|LFE=c0|BL=c0|BR=c0"   # EAC3 của ffmpeg chỉ mã hóa tối đa 5.1; phim thật là 7.1 + 5.1 nên nặng hơn chút
    subprocess.run(base_cmd(ff) + ["-f", "lavfi", "-i", f"anoisesrc=d={sec}:c=pink:r=48000:a=0.2", "-f", "lavfi", "-i", f"anoisesrc=d={sec}:c=brown:r=48000:a=0.2",
                                   "-filter_complex", f"[0:a]{lay}[a0];[1:a]{lay}[a1]", "-map", "[a0]", "-map", "[a1]", "-c:a", "eac3", "-b:a", "640k", str(src)], check=True)

    def job(tracks, parts):
        cmds = []
        for k in range(parts):
            c = base_cmd(ff) + ["-ss", f"{k * sec / parts:.3f}", "-t", f"{sec / parts:.3f}", "-i", str(src)]
            for j, tr in enumerate(tracks):
                c += ["-map", f"0:{tr}", f"-c:a:{j}", "aac", f"-b:a:{j}", "192k", f"-ac:a:{j}", "2", f"-ar:a:{j}", "48000"]
            cmds.append(c + [str(d / f"o-{'-'.join(map(str, tracks))}-{parts}-{k}.mkv")])
        return cmds

    cases = [("1 tiến trình, 2 tiếng (cách đang chạy)", [job([0, 1], 1)[0]]), ("2 tiến trình, mỗi tiếng một", job([0], 1) + job([1], 1)),
             ("4 tiến trình: 2 tiếng x 2 lát thời gian", job([0], 2) + job([1], 2)), ("8 tiến trình: 2 tiếng x 4 lát", job([0], 4) + job([1], 4))]
    base = None
    for name, cmds in cases:
        wall, rcs = ffrun(cmds)
        base = base or wall
        rec(name, secs=wall, x_realtime_total=2 * sec / wall, so_voi_cach_cu=base / wall, uoc_tinh_phim_7470s_giay=wall * 7470 / sec, rc=rcs if any(rcs) else 0)


# ----------------------------------------------------------------------------- 4. đội máy: producer + 19 worker
def cmd_fleet_prod(a):
    ensure_rel()
    d = Path("perf-fleet")
    d.mkdir(exist_ok=True)
    base = d / "base.bin"
    rand_file(base, a.mb)
    files = []
    for i in range(a.n):
        p = d / f"{RUN}-chunk{i:02d}.bin"
        p.unlink(missing_ok=True)
        os.link(base, p)
        files.append(p)
    t0 = time.time()

    def up(p):
        r = gh("release", "upload", TAG, str(p), "--clobber", check=False)
        return time.time(), r.returncode

    rs = pmap(up, files, a.n)
    done = [x[0] for x in rs]
    rec("upload cùng lúc", t_start=t0, n=a.n, chunk_mb=a.mb, agg_mbps=mbps((a.mb << 20) * a.n, max(done) - t0), first_done_s=min(done) - t0,
        last_done_s=max(done) - t0, fails=sum(1 for x in rs if x[1]), done_epochs=done)


def cmd_fleet_work(a):
    t_start = time.time()
    name = f"{RUN}-chunk{a.idx:02d}.bin"
    url = f"{GH_BASE}/{REPO}/releases/download/{TAG}/{name}"
    want, seen = a.mb << 20, None
    while time.time() - t_start < 900 and seen is None:   # hỏi sự có mặt của file (không tốn hạn mức API): chỉ lấy 1 byte đầu
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-0", **UA}), timeout=20) as r:
                r.read()
            seen = time.time()
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(1)
    if seen is None:
        return rec("worker", error="không thấy đoạn sau 15 phút", t_start=t_start)
    dst = Path("perf-fleet-dl")
    dst.mkdir(exist_ok=True)
    f = dst / name
    for _ in range(30):   # file đang được ghi dở thì kích thước chưa đủ: thử lại
        subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", str(f), url], check=False)
        if f.exists() and f.stat().st_size == want:
            break
        time.sleep(1)
    t_dl = time.time()
    size_ok = f.exists() and f.stat().st_size == want
    f.unlink(missing_ok=True)
    acct, tok, proj = cf_env()
    d = Path("perf-fleet-cf")
    items = make_set(d, 230, 650_000, "w")   # 150 MB mảnh duy nhất của máy này
    jwt = pd.upload_token(acct, proj, tok)
    sec, st, nbk = upload_set(jwt, items, 8, 10 << 20)
    rec("worker", idx=a.idx, t_start=t_start, t_seen=seen, t_dl_done=t_dl, dl_s=t_dl - seen, dl_mbps=mbps(want, t_dl - seen),
        cf_150MB_s=sec, cf_mbps=mbps(230 * 650_000, sec), cf_errors=st, dl_size_ok=size_ok)


# ----------------------------------------------------------------------------- 5. torrent
def cmd_torrent(a):
    import magnet
    src = os.environ.get("MAGNET", "")
    if not magnet.is_magnet(src):
        return rec("torrent", note="không có biến MAGNET hợp lệ, bỏ qua")
    torrent = magnet.get_metadata(src, None)
    name, files = magnet.list_files(torrent)
    f = magnet.pick(files, "")
    rec("torrent", file_mb=f["size"] / 1e6, files=len(files))

    def aria(secs):
        d = Path("perf-bt-aria")
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
        port, secret = magnet.free_port(), "perf"
        cmd = ["aria2c", f"--dir={d}", "--seed-time=0", "--follow-torrent=true", "--file-allocation=none", "--bt-max-peers=100",
               f"--bt-tracker={magnet.TRACKERS}", "--enable-dht=true", "--enable-peer-exchange=true", "--console-log-level=error",
               "--summary-interval=0", "--enable-rpc", f"--rpc-listen-port={port}", f"--rpc-secret={secret}", f"--select-file={f['i']}", str(torrent)]
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        rpc, t0, got, first = magnet.Rpc(port, secret), time.time(), 0, None
        try:
            while time.time() - t0 < secs:
                time.sleep(3)
                try:
                    st = magnet.snapshot(rpc)
                except (OSError, ValueError):
                    continue
                if st:
                    got = int(st["completedLength"])
                    if first is None and got >= 100e6:
                        first = time.time() - t0
        finally:
            p.kill()
            p.wait()
        return got, first, None

    def lt_run(seq, secs):
        import libtorrent as lt
        d = Path("perf-bt-lt")
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
        ses = lt.session({"listen_interfaces": "0.0.0.0:6881", "enable_dht": True, "enable_lsd": False})
        ti = lt.torrent_info(str(torrent))
        p = lt.add_torrent_params()
        p.ti, p.save_path = ti, str(d)
        p.trackers = magnet.TRACKERS.split(",")
        p.file_priorities = [4 if i == f["i"] - 1 else 0 for i in range(ti.num_files())]   # số file của aria2 tính từ 1
        if seq:
            p.flags |= lt.torrent_flags.sequential_download
        h = ses.add_torrent(p)
        fi = f["i"] - 1
        pr = ti.map_file(fi, 0, 1)
        plen, p0, off0 = ti.piece_length(), pr.piece, pr.start
        t0, first, got, prefix = time.time(), None, 0, 0
        while time.time() - t0 < secs:
            time.sleep(3)
            got = h.status().total_wanted_done
            k = 0
            while p0 + k < ti.num_pieces() and h.have_piece(p0 + k):
                k += 1
            prefix = max(0, k * plen - off0)
            if first is None and prefix >= 100e6:
                first = time.time() - t0
        path = d / ti.files().file_path(fi)
        h.pause()
        ses.remove_torrent(h)
        return got, first, (path, prefix)

    runs = [("aria2", aria), ("libtorrent tuần tự", lambda s: lt_run(True, s)), ("libtorrent hiếm nhất (mặc định)", lambda s: lt_run(False, s))]
    cut = None
    for rnd, order in enumerate((runs, runs[::-1])):
        for label, fn in order:
            got, first, extra = fn(a.secs)
            rec(f"torrent vòng {rnd + 1}: {label}", avg_mbps=got / 1e6 / a.secs, mb=got / 1e6, first_100MB_s=first if first else "chưa tới")
            if extra and "tuần tự" in label and extra[1] > 50e6:
                cut = extra
    if cut:   # cắt file tải dở theo thứ tự: đọc thẳng file và đọc qua pipe
        path, prefix = cut
        for mode in ("file", "pipe"):
            od = Path(f"perf-bt-cut-{mode}")
            shutil.rmtree(od, ignore_errors=True)
            od.mkdir()
            ff = base_cmd("ffmpeg")[:-1]
            cmd = ff + ["-i", "pipe:0" if mode == "pipe" else str(path), "-map", "0:v:0", "-c", "copy", "-f", "segment", "-segment_times", "30,60,90",
                        "-reset_timestamps", "1", str(od / "s%02d.mkv")]
            if mode == "pipe":
                r = subprocess.run(f"head -c {prefix} '{path}' | {' '.join(map(repr, cmd))}", shell=True, capture_output=True, text=True)
            else:
                r = subprocess.run(cmd, capture_output=True, text=True)
            segs = sorted(od.glob("s*.mkv"))
            rec(f"cắt file tải dở ({mode})", prefix_mb=prefix / 1e6, rc=r.returncode, segments=len(segs), stderr=(r.stderr or "")[-160:].replace("\n", " | "))


# ----------------------------------------------------------------------------- 6. tổng hợp
def cmd_summary(a):
    try:
        cmd_cfcheck(a.inp)
    except Exception as e:   # noqa: BLE001
        rec("retention check", error=str(e)[:200])
    data = {}
    for f in Path(a.inp).rglob("*.json"):
        if not f.name.startswith("_"):
            data[f.stem] = json.loads(f.read_text())
    prod = data.get("fleet-prod", {}).get("upload cùng lúc", {})
    ws = [v["worker"] for k, v in data.items() if k.startswith("fleet-w") and "worker" in v and "idx" in v["worker"]]
    if prod and ws:
        done = prod["done_epochs"]
        lag = [w["t_seen"] - done[w["idx"]] for w in ws if w["idx"] < len(done)]
        st = lambda xs: f"min {min(xs):.1f} / trung vị {statistics.median(xs):.1f} / max {max(xs):.1f}"
        rec("đội máy: tổng hợp", workers=len(ws), producer_upload=f"{prod['agg_mbps']} MB/s tổng, xong sau {prod['last_done_s']}s",
            tre_thay_file_sau_khi_up_xong_s=st(lag), tai_xuong_mbps=st([w["dl_mbps"] for w in ws]), upload_cf_mbps=st([w["cf_mbps"] for w in ws]),
            lech_giua_may_nhanh_nhat_va_cham_nhat_s=max(w["t_dl_done"] for w in ws) - min(w["t_dl_done"] for w in ws))
    r = gh("api", f"repos/{REPO}/actions/runs/{RUN}/jobs?per_page=100", check=False)
    if r.returncode == 0:
        jobs = json.loads(r.stdout).get("jobs", [])
        ts = lambda s: time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))
        rows = [(j["name"], ts(j["started_at"]) - ts(j["created_at"]), ts(j["started_at"])) for j in jobs if j.get("started_at") and j.get("created_at")]
        fl = [x for x in rows if x[0].startswith("fleet-work")]
        if fl:
            t0 = min(x[2] for x in rows if x[0].startswith("fleet"))
            rec("khởi động job (created→started)", fleet_workers=len(fl), queue_s=f"min {min(x[1] for x in fl):.0f} / max {max(x[1] for x in fl):.0f}",
                tat_ca_chay_sau_s=max(x[2] for x in fl) - t0)
    gh("release", "delete", TAG, "--cleanup-tag", "-y", check=False)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "_all.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))


def cmd_timeit(a):
    rest = [x for x in a.rest if x != "--"]
    t = time.time()
    rc = subprocess.run(rest).returncode
    rec(a.name, secs=time.time() - t, rc=rc)
    sys.exit(rc)


def cmd_lap(a):
    rec(a.name, secs=time.time() - float(a.t0))


def main():
    global JOB
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", default="job")
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("gh"); g.add_argument("--mb", type=int, default=250); g.add_argument("--streams", default="1,2,4,8,16")
    c = sp.add_parser("cf"); c.add_argument("--files", type=int, default=700)
    sp.add_parser("coord")
    e = sp.add_parser("enc"); e.add_argument("--static", default=""); e.add_argument("--secs", type=int, default=40)
    u = sp.add_parser("audio"); u.add_argument("--secs", type=int, default=600)
    p = sp.add_parser("fleet-prod"); p.add_argument("--n", type=int, default=19); p.add_argument("--mb", type=int, default=330)
    w = sp.add_parser("fleet-work"); w.add_argument("--idx", type=int, required=True); w.add_argument("--mb", type=int, default=330)
    t = sp.add_parser("torrent"); t.add_argument("--secs", type=int, default=60)
    m = sp.add_parser("timeit"); m.add_argument("name"); m.add_argument("rest", nargs=argparse.REMAINDER)
    l = sp.add_parser("lap"); l.add_argument("name"); l.add_argument("t0")
    s = sp.add_parser("summary"); s.add_argument("--inp", default="perf-in")
    a = ap.parse_args()
    JOB = a.job
    {"gh": cmd_gh, "cf": cmd_cf, "coord": cmd_coord, "enc": cmd_enc, "audio": cmd_audio, "fleet-prod": cmd_fleet_prod,
     "fleet-work": cmd_fleet_work, "torrent": cmd_torrent, "timeit": cmd_timeit, "lap": cmd_lap, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()

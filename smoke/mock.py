import json, http.server, socketserver, datetime, os, pathlib
now = datetime.datetime.now(datetime.timezone.utc)
iso = lambda h: (now - datetime.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
B = "http://10.0.2.2:8787"
def film(title, h, **kw):
    return {"title": title, "category": "normal", "duration": 3000, "renditions": ["720p"], "bytes": 900000000,
            "master": B + "/hls/master.m3u8", "site": 2, "added_at": iso(h), "muxed": True, **kw}
g = {"id": "series-mau", "name": "Pho Khong Ngu", "type": "series"}
def pic(n): return {"thumb": B + f"/hls/t{n}.jpg"}
videos = {"f": film("The.Great.Flood.2025.1080p.NF.WEB-DL", 1, movie=True, **pic(4)), "a": film("Ben Cang Chieu", 2, movie=True, year="2026", tmdb={"id": 550, "type": "movie"}, **pic(1)), "b": film("Dinh May", 30, category="long", movie=True, year="2025", **pic(2)),
          "c": film("Rung Lang", 80, movie=True, year="2025", **pic(3)), "d": film("Cat Do", 120, movie=True, year="2026", **pic(4)),
          "s1": film("Ca truc dau", 50, group=g, season=1, episode=1, **pic(5)), "s2": film("Ben so 9", 51, group=g, season=1, episode=2, **pic(6)),
          "s3": film("Mat song", 52, group=g, season=1, episode=3, **pic(2))}
st = lambda i: "active" if i > 27 else "near_limit" if i > 22 else "full"
sites = [{"site": i, "project": f"vcdn-s{i}", "status": st(i), "bytes": {"active": 9000000000, "near_limit": 20000000000, "full": 22000000000}[st(i)], "cap": 25000000000, "movies": 2, "url": B} for i in range(30, 0, -1)]
def job(i, name, status, concl="", **kw):
    return {"id": i, "name": name, "status": status, "conclusion": concl, "step": "Tai video", "done": 2, "total": 8, "at": iso(1), "started": iso(1), "ended": iso(0), "url": "https://github.com/x/y/actions/runs/1", **kw}
jobs = [job(11, "add: Magnet demo [m1]", "in_progress"), job(12, "add: HLS demo [h1]", "in_progress"), job(13, "add: Dang cho [w1]", "queued"),
        job(14, "add: Can hoi [q1]", "completed", "success", decision={"keep": True, "est_min": 30, "reasons": [{"code": "codec", "detail": "Codec khong copy duoc"}]}),
        job(15, "add: Bi loi [e1]", "completed", "failure"), job(16, "add: Ben Cang Chieu [a]", "completed", "success")]
prog = {"m1": {"stage": "download", "done": 620000000, "total": 1000000000, "speed": 18000000}, "h1": {"src": "fetch", "provider": "m3u8", "stage": "download", "done": 540000000, "total": 1000000000, "speed": 9000000}}
def detail(i):
    j = next(x for x in jobs if x["id"] == i)
    return {**j, "run_number": i, "steps": [{"name": "Tai video", "status": "in_progress", "conclusion": None, "started": iso(1), "completed": None}]}
torrent = {"ok": True, "name": "Series.Demo.S01", "src": "torrent:x", "files": [
    {"i": 1, "path": "Series.Demo.S01/Series.Demo.S01E01.mkv", "size": 900000000, "video": True},
    {"i": 2, "path": "Series.Demo.S01/Series.Demo.S01E02.mkv", "size": 900000000, "video": True},
    {"i": 3, "path": "Series.Demo.S01/Series.Demo.S01E01.vi.srt", "size": 40000, "video": False}]}
class H(http.server.SimpleHTTPRequestHandler):
    def send(self, d):
        b = json.dumps(d).encode(); self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        p = self.path.split("?")[0]
        if p.startswith("/hls/"): return super().do_GET()
        if p == "/api/library": return self.send({"videos": videos})
        if p == "/api/sites": return self.send({"sites": sites})
        if p == "/api/jobs": return self.send(jobs)
        if p == "/api/pikpak": return self.send({"accounts": [{"id": "a", "label": "acc1", "hint": "abc…", "exp": None}]})
        if p == "/api/server": return self.send({"items": {"a": {"name": "", "vi": "Phim mau A", "year": "2026", "genres": ["Hanh dong"], "at": 2}}})
        if p == "/api/magnet/progress": return self.send(prog)
        if p.startswith("/api/jobs/"): return self.send(detail(int(p.split("/")[-1])))
        if p.startswith("/api/subs/"): return self.send({"subs": [{"dir": "s0", "name": "Tieng Viet", "lang": "vi", "default": True}]})
        if p == "/api/magnet/scan": return self.send({"count": 1, "items": {"0": torrent}})
        self.send_error(404)
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        if self.path == "/api/magnet/scan": return self.send({"req": "abcd1234", "urls": json.loads(body)["urls"]})
        self.send({"ok": True, "ids": ["z"]})
socketserver.ThreadingTCPServer.allow_reuse_address = True
os.chdir(pathlib.Path(__file__).parent / "www")
socketserver.ThreadingTCPServer(("0.0.0.0", 8787), H).serve_forever()

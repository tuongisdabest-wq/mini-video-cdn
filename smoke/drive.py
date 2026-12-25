import subprocess, time, re, sys, pathlib, html
PKG = "com.tuong.cdnmini"
out = pathlib.Path("smoke/shots"); out.mkdir(parents=True, exist_ok=True)
report = []
def adb(*a): return subprocess.run(["adb", *a], capture_output=True, text=True, timeout=120).stdout
def nodes():
    for _ in range(4):
        adb("shell", "rm", "-f", "/sdcard/u.xml")
        adb("shell", "uiautomator", "dump", "/sdcard/u.xml")
        x = adb("shell", "cat", "/sdcard/u.xml")
        if "<node" in x: break
        time.sleep(1)
    res = []
    for m in re.finditer(r'<node [^>]*?text="([^"]*)"[^>]*?content-desc="([^"]*)"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x):
        t, desc, a, b, c, d = m.groups(); a, b, c, d = int(a), int(b), int(c), int(d)
        if c > a and d > b and (t or desc): res.append((html.unescape(t or desc), (a + c) // 2, (b + d) // 2))
    return res
def find(text):
    n = nodes()
    hit = [x for x in n if x[0] == text] or [x for x in n if x[0].startswith(text)]
    return hit[-1] if hit else None
NAV = {"Trang chủ": 138, "Phim": 339, "+": 540, "Đang tải": 741, "Kho": 939}
def nav(name): at(NAV[name], 2075, 3); report.append("nav " + name)
def tap(text, long=False, scroll=True):
    for i in range(5):
        h = find(text)
        if h:
            x, y = str(h[1]), str(h[2])
            report.append(f"tap {text!r} @ {x},{y} -> {h[0]!r}")
            if long: adb("shell", "input", "swipe", x, y, x, y, "900")
            else: adb("shell", "input", "tap", x, y)
            time.sleep(3); return True
        if not scroll: break
        adb("shell", "input", "swipe", "500", "1600", "500", "900", "300"); time.sleep(1)
    report.append("KHONG THAY: " + text); return False
def at(x, y, wait=2): adb("shell", "input", "tap", str(x), str(y)); time.sleep(wait)
def shot(name):
    time.sleep(1)
    (out / f"{name}.png").write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout)
    alive = adb("shell", "pidof", PKG).strip()
    report.append(f"{name}: {'ok' if alive else 'APP DA TAT'}")
    if not alive: start()
def back(): adb("shell", "input", "keyevent", "4"); time.sleep(2)
def start(): adb("shell", "am", "start", "-n", PKG + "/.MainActivity"); time.sleep(6)
def step(f):
    try: f()
    except Exception as e: report.append(f"LOI SCRIPT: {e}")
adb("install", "-r", "android/app/build/outputs/apk/debug/app-debug.apk")
adb("logcat", "-c")
start(); shot("00-login")
HEAD = '<?xml version="1.0" encoding="utf-8"?><map>'
def put(name, body):
    pathlib.Path("/tmp/p.xml").write_text(HEAD + body + "</map>")
    adb("push", "/tmp/p.xml", f"/data/local/tmp/{name}.xml")
    adb("shell", "run-as", PKG, "cp", f"/data/local/tmp/{name}.xml", f"shared_prefs/{name}.xml")
adb("shell", "am", "force-stop", PKG); adb("shell", "run-as", PKG, "mkdir", "-p", "shared_prefs")
put("session", '<string name="base">http://10.0.2.2:8787</string><string name="cookie">s=1.test</string>')
now = int(time.time() * 1000)
put("watch", f'<string name="s2">8000,20000,{now}</string><string name="b">17000,20000,{now - 1000}</string>'.replace("8000,20000", "16000,45000").replace("17000,20000", "18000,60000"))
put("kho", '<long name="seen" value="300000000000" />')
def home():
    adb("shell", "am", "force-stop", PKG); start()
def report_screen(): home(); shot("01-trangchu")
def films():
    nav("Phim"); time.sleep(3); shot("02-phim")
    adb("shell", "input", "swipe", "500", "1800", "500", "500", "300"); time.sleep(2); shot("03-phim-duoi")
    nav("Trang chủ"); nav("Phim"); tap("Phim bộ", scroll=False)
    shot("04-phim-bo")
    tap("Pho Khong Ngu"); time.sleep(3); shot("05-trang-phim")
    tap("Xem"); time.sleep(3); shot("06-player"); time.sleep(5); shot("06b-player-an"); adb("shell", "input", "tap", "600", "400"); time.sleep(1.5); (out / "06c-player-nut.png").write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout); time.sleep(5); adb("shell", "input", "tap", "600", "400"); report.append("NUT PLAYER: " + repr(nodes())); (out / "06d-player-nut2.png").write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout)
    back(); time.sleep(2); shot("07-sau-player")
    back(); shot("08-ve-phim")
def manage():
    home(); nav("Phim"); tap("Quản lý phim", scroll=False); shot("09-quanly"); tap("Dinh May", long=True); shot("10-chon")
def add():
    home(); nav("+"); shot("11-bang-them"); tap("Nhập chi tiết", scroll=False); shot("12-them-chitiet")
    home(); nav("+"); tap("Magnet", scroll=False); shot("13-magnet")
def queue():
    home(); nav("Đang tải"); shot("14-dangtai")
    tap("Magnet demo"); shot("15-magnet-job"); back()
    tap("HLS demo"); shot("16-hls-job"); back()
def raw(name): (out / f"{name}.png").write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout)
def store():
    home(); nav("Kho"); shot("17-kho")
    rec = subprocess.Popen(["adb", "shell", "screenrecord", "--time-limit", "5", "--size", "720x1560", "/sdcard/kho.mp4"])
    time.sleep(1.2); adb("shell", "input", "tap", "540", "900"); rec.wait(timeout=60); time.sleep(1)
    adb("pull", "/sdcard/kho.mp4", str(out / "kho.mp4"))
    tap("Xem tất cả kho"); shot("19-tatca-kho"); at(177, 678, 3); shot("20-mot-kho")
def server():
    home(); nav("Kho"); tap("Server app"); shot("21-server")
def tools():
    home(); nav("Kho"); tap("Công cụ và cài đặt"); shot("22-congcu")
    tap("Cài đặt", scroll=False); tap("Sáng", scroll=False); shot("23-sang")
    home(); shot("24-trangchu-sang"); nav("Phim"); shot("25-phim-sang")
def art():
    home(); nav("Phim"); time.sleep(12); shot("02-phim")
    report.append("ART:" + adb("logcat", "-d", "-s", "ARTDBG:W"))
for f in (art,):
    step(f)
crash = adb("logcat", "-d", "-s", "AndroidRuntime:E")
(out / "report.txt").write_text("\n".join(report) + "\n\n--- crash ---\n" + crash[-12000:])

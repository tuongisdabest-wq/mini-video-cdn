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
adb("install", "-r", "android/app/build/outputs/apk/release/app-release.apk")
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
def raw(name): (out / f"{name}.png").write_bytes(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout)
def main_screens():
    home(); time.sleep(8); shot("01-trangchu")
    tap("Phim", scroll=False); time.sleep(8); shot("02-phim")
    tap("Đang tải", scroll=False); shot("03-dangtai")
    tap("Kho", scroll=False); shot("04-kho")
def add():
    home(); tap("Thêm phim", scroll=False); shot("05-bang-them"); tap("Nhập chi tiết", scroll=False)
    tap("Dán link, mỗi link một dòng", scroll=False)
    adb("shell", "input", "text", "https://a.com/The.Great.Flood.2025.1080p.mkv"); adb("shell", "input", "keyevent", "66"); time.sleep(2)
    adb("shell", "input", "text", "https://drive.google.com/file/d/1aB9xQabcdefgh/view"); adb("shell", "input", "keyevent", "66"); time.sleep(2)
    back(); shot("06-them-phim")
    tap("Tùy chọn thêm"); adb("shell", "input", "swipe", "500", "1500", "500", "700", "300"); time.sleep(2); shot("07-tuy-chon")
def tmdb():
    home(); tap("Phim", scroll=False); time.sleep(3); tap("The Great Flood"); shot("08-trang-phim")
    tap("TMDB", scroll=False); time.sleep(20); shot("09-gan-tmdb")
    back(); back()
def player():
    home(); time.sleep(3); tap("Xem ngay", scroll=False); time.sleep(5); raw("10-player"); back()
def server():
    home(); tap("Kho", scroll=False); tap("Server app"); shot("11-server")
for f in (main_screens, add, tmdb, player, server):
    step(f)
crash = adb("logcat", "-d", "-s", "AndroidRuntime:E")
(out / "report.txt").write_text("\n".join(report) + "\n\n--- crash ---\n" + crash[-12000:])

import subprocess, time, re, sys, pathlib, html
PKG = "com.tuong.cdnmini"
out = pathlib.Path("smoke/shots"); out.mkdir(parents=True, exist_ok=True)
report = []
def adb(*a): return subprocess.run(["adb", *a], capture_output=True, text=True, timeout=120).stdout
def nodes():
    for _ in range(4):
        adb("shell", "uiautomator", "dump", "/sdcard/u.xml")
        x = adb("shell", "cat", "/sdcard/u.xml")
        if "<node" in x: break
        time.sleep(1)
    res = []
    for m in re.finditer(r'<node [^>]*?text="([^"]*)"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x):
        t, a, b, c, d = m.groups(); res.append((html.unescape(t), (int(a) + int(c)) // 2, (int(b) + int(d)) // 2))
    return res
def find(text):
    n = nodes()
    hit = [x for x in n if x[0] == text] or [x for x in n if x[0].startswith(text)]
    return hit[-1] if hit else None
NAV = {"Tổng quan": 99, "Thư viện": 320, "Hàng đợi": 541, "Server": 761, "Thêm": 981}
def tap(text, long=False, scroll=True):
    if not scroll and text in NAV:
        adb("shell", "input", "tap", str(NAV[text]), "2030"); time.sleep(3); return True
    for i in range(6):
        h = find(text)
        if h:
            x, y = str(h[1]), str(h[2])
            report.append(f"tap {text!r} @ {x},{y} -> {h[0]!r}")
            if long: adb("shell", "input", "swipe", x, y, x, y, "900")
            else: adb("shell", "input", "tap", x, y)
            time.sleep(3); return True
        if not scroll: break
        adb("shell", "input", "swipe", "500", "1500", "500", "700", "300"); time.sleep(1)
    report.append("KHONG THAY: " + text); return False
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
prefs = '<?xml version="1.0" encoding="utf-8"?><map><string name="base">http://10.0.2.2:8787</string><string name="cookie">s=1.test</string></map>'
pathlib.Path("/tmp/session.xml").write_text(prefs)
adb("shell", "am", "force-stop", PKG); adb("push", "/tmp/session.xml", "/data/local/tmp/session.xml")
adb("shell", "run-as", PKG, "mkdir", "-p", "shared_prefs"); adb("shell", "run-as", PKG, "cp", "/data/local/tmp/session.xml", "shared_prefs/session.xml")
start(); shot("01-tongquan")
report.append("NUT: " + repr(nodes()))
adb("shell", "uiautomator", "dump", "/sdcard/u.xml"); (out / "ui.xml").write_text(adb("shell", "cat", "/sdcard/u.xml"))
report.append("SIZE: " + adb("shell", "wm", "size") + adb("shell", "wm", "density"))
def sites(): tap("3 site"); shot("02-khosite"); back()
def library():
    tap("Thư viện", scroll=False); shot("03-thuvien")
    tap("Phim mau A"); time.sleep(6); shot("04-phat"); tap("Sửa sub"); shot("05-sub"); back(); back()
    tap("Phim mau B", long=True); shot("06-chon"); tap("Thao tác"); shot("07-thaotac"); tap("Đổi loại"); shot("08-doiloai"); back(); tap("Bỏ chọn")
    tap("Series mau"); shot("09-phimbo"); tap("Sub từ zip"); shot("10-zip"); back(); back()
def queue():
    tap("Hàng đợi", scroll=False); shot("11-hangdoi")
    tap("Magnet demo"); shot("12-magnet-job"); back()
    tap("HLS demo"); shot("13-hls-job"); back()
    tap("Can hoi"); shot("14-quyetdinh"); back()
def server():
    tap("Server", scroll=False); shot("15-server"); tap("Sửa"); shot("16-server-sua"); tap("Đóng", scroll=False)
def more():
    tap("Thêm", scroll=False); shot("17-them")
    tap("Thêm phim"); shot("18-themphim"); back()
    tap("Magnet"); tap("Dán một hoặc nhiều magnet"); adb("shell", "input", "text", "magnet:?xt=urn:btih:" + "a" * 40); time.sleep(1); back()
    tap("Lấy danh sách file"); time.sleep(6); shot("19-magnet"); back()
    tap("Tốc độ CDN"); tap("Bắt đầu đo"); time.sleep(5); shot("20-tocdo"); back()
    tap("HLS Lab"); shot("21-lab"); back()
    tap("Cài đặt"); shot("22-caidat"); tap("Sáng"); shot("23-sang"); back()
for f in (sites, library, queue, server, more): step(f); start()
crash = adb("logcat", "-d", "-s", "AndroidRuntime:E")
(out / "report.txt").write_text("\n".join(report) + "\n\n--- crash ---\n" + crash[-12000:])

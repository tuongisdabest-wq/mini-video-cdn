import collections, json, os, time, urllib.error, urllib.request

key = os.environ["GEMINI_API_KEY"].strip()
models = ["gemini-helium", "gemini-3.5-flash-lite"]
body = json.dumps({"contents": [{"parts": [{"text": "Dịch sang tiếng Việt: How are you?"}]}]}).encode()
res = {m: collections.Counter() for m in models}
for i in range(20):
    for m in models:
        req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", body,
                                     {"x-goog-api-key": key, "content-type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=60).read()
            res[m]["OK"] += 1
        except urllib.error.HTTPError as e:
            res[m][str(e.code)] += 1
        except OSError:
            res[m]["timeout"] += 1
    print(i + 1, {m: dict(c) for m, c in res.items()}, flush=True)
    time.sleep(15)

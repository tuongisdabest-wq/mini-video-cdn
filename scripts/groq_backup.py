#!/usr/bin/env python3
"""Chạy autosub, thêm dự phòng: Helium trả 503 thì đợt câu đó chuyển NGAY sang Groq (chỉ dịch chữ).
Groq lỗi thì autosub tự chuyển tiếp các model Gemini còn lại. Đợt sau vẫn thử Helium trước.
"""
import json, os, sys, time, urllib.error
import autosub

GROQ_MODEL = "openai/gpt-oss-120b"
HELIUM = "gemini-helium"
NEAR = 20            # số câu trước/sau gửi làm ngữ cảnh (gói miễn phí giới hạn 8K token/phút)
MAX_WAIT = 120       # Groq bắt chờ lâu hơn (hết hạn mức ngày) thì thôi dùng Groq

_gemini, _engine, _http = autosub.gemini, autosub.engine, autosub.http
state = {"busy": False, "off": False, "lines": 0}
autosub.LABELS[GROQ_MODEL] = "Groq"


def http(url, *args, **kwargs):
    try:
        return _http(url, *args, **kwargs)
    except urllib.error.HTTPError as e:
        if e.code == 503 and HELIUM in url and os.environ.get("GROQ_API_KEY", "").strip() and not state["off"]:
            state["busy"] = True
            raise urllib.error.URLError("helium 503") from None   # để autosub không thử lại Helium
        raise


def groq(lines, context=(), note="", title="", script=()):
    key = os.environ.get("GROQ_API_KEY", "").strip()
    near = script[max(0, lines[0][0] - NEAR):lines[-1][0] + NEAR + 1]
    body = {"model": GROQ_MODEL, "reasoning_effort": "low",
            "messages": [{"role": "user", "content": autosub.build_prompt(lines, context, note, title, near)}]}
    for _ in range(4):
        try:
            reply = json.loads(_http(autosub.GROQ + "chat/completions", body, {"authorization": "Bearer " + key}, timeout=90)[1])
            text = reply["choices"][0]["message"]["content"]
            got = {int(x["id"]): " ".join(str(x["vi"]).split()) for x in json.loads(text[text.index("["):text.rindex("]") + 1])}
            if set(got) != {i for i, _ in lines} or not all(got.values()):
                raise ValueError
            return got
        except urllib.error.HTTPError as e:
            print(f"Groq: HTTP {e.code}", flush=True)
            if e.code in (401, 403):
                state["off"] = True
            if e.code != 429:
                break
            try:
                wait = float(e.headers.get("retry-after") or 60)
            except ValueError:
                wait = 60
            if wait > MAX_WAIT:
                state["off"] = True
                break
            time.sleep(wait + 1)
        except (urllib.error.URLError, OSError, KeyError, IndexError, TypeError, ValueError):
            break
    raise autosub.Fail("Groq không dịch được")


def gemini(key, lines, context=(), models=None, note="", title="", script=(), audio=None):
    state["busy"] = False
    try:
        return _gemini(key, lines, context, models, note, title, script, audio)
    except autosub.Fail:
        if not state["busy"]:
            raise
    print("Helium 503, chuyển sang Groq", flush=True)
    got = groq(lines, context, note, title, script)
    state["lines"] += len(got)
    return got


def engine(*args, **kwargs):
    call, used = _engine(*args, **kwargs)

    def counted(*a, **k):
        before = state["lines"]
        got = call(*a, **k)
        n = state["lines"] - before
        if n:   # ghi đúng tên model đã dịch vào bản nháp
            used[HELIUM] = used.get(HELIUM, 0) - n
            used[GROQ_MODEL] = used.get(GROQ_MODEL, 0) + n
        counted.good = call.good
        return got

    return counted, used


autosub.http, autosub.gemini, autosub.engine = http, gemini, engine

if __name__ == "__main__":
    try:
        autosub.main()
    except Exception as e:  # noqa: BLE001 - không để traceback lộ link hay lời thoại
        print(f"::error::{e if isinstance(e, autosub.Fail) else type(e).__name__}")
        sys.exit(1)

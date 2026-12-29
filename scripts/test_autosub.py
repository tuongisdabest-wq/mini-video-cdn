import unittest
import autosub


class T(unittest.TestCase):
    cues = [(i * 2.0, i * 2.0 + 1.5, f"line {i}") for i in range(130)]

    def test_audio_url(self):
        m = 'x\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",DEFAULT=YES,URI="audio/ja/index.m3u8"\n'
        self.assertEqual(autosub.audio_url("https://h/videos/a/1/master.m3u8", m), "https://h/videos/a/1/audio/ja/index.m3u8")
        self.assertEqual(autosub.audio_url("https://h/m.m3u8", "#EXTM3U"), "https://h/m.m3u8")

    def test_vietnamese_skips_gemini(self):
        def boom(*a):
            raise AssertionError("không được gọi Gemini")
        self.assertEqual(autosub.choose("vi", self.cues, "k", boom), (self.cues, 0))

    def test_translate_keeps_times(self):
        out, _ = autosub.choose("ja", self.cues, "k", lambda k, ls, ctx: {i: f"câu {i}" for i, _ in ls})
        self.assertEqual(out[129], (258.0, 259.5, "câu 129"))

    def test_one_blocked_part_keeps_original(self):
        def call(k, ls, ctx):
            if any(i == 7 for i, _ in ls):
                raise autosub.Blocked("bị chặn")
            return {i: "ok" for i, _ in ls}
        out, failed = autosub.choose("en", self.cues, "k", call)
        self.assertEqual((out[7][2], out[100][2], failed > 0), ("line 7", "ok", True))

    def test_prompt_has_context_note_and_title(self):
        seen = []
        def call(k, ls, ctx):
            seen.append(ctx)
            return {i: f"câu {i}" for i, _ in ls}
        autosub.choose("ja", self.cues, "k", call)
        text = autosub.build_prompt([(60, "line 60")], seen[1], note="xưng ông tui", title="Đi chơi")
        for part in ("câu 59", "xưng ông tui", "Đi chơi"):
            self.assertIn(part, text)

    def test_engine_only_uses_gemini(self):
        seen = []
        def gem(k, ls, ctx, models, *extra):
            seen.append(models[0])
            raise autosub.Fail("503")
        old = autosub.gemini, autosub.time.sleep
        autosub.gemini, autosub.time.sleep = gem, lambda s: None
        try:
            with self.assertRaises(autosub.Fail):
                autosub.engine("auto", "g")[0](None, [(0, "a")])
        finally:
            autosub.gemini, autosub.time.sleep = old
        self.assertEqual(seen, autosub.MODELS * 2)
        self.assertEqual(autosub.order("flash")[:2], ["gemini-3.8-flash", "gemini-helium"])

    def test_groq_cues_drop_silence(self):
        segs = [{"start": 0, "end": 1, "text": " hi "}, {"start": 1, "end": 2, "text": "x", "no_speech_prob": 0.9, "avg_logprob": -2}]
        self.assertEqual(autosub.groq_cues(segs), [(0.0, 1.0, "hi")])

    def test_all_fail_attaches_nothing(self):
        def fail(*a):
            raise autosub.Fail("x")
        with self.assertRaises(autosub.Fail):
            autosub.choose("ko", self.cues, "k", fail)


if __name__ == "__main__":
    unittest.main()

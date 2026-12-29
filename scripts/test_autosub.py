import unittest
import autosub


class T(unittest.TestCase):
    cues = [(i * 2.0, i * 2.0 + 1.5, f"line {i}") for i in range(130)]

    def test_srt(self):
        self.assertEqual(autosub.srt([(3661.5, 3662, "xin chào")]), "1\n01:01:01,500 --> 01:01:02,000\nxin chào\n")

    def test_audio_url(self):
        m = 'x\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",DEFAULT=YES,URI="audio/ja/index.m3u8"\n'
        self.assertEqual(autosub.audio_url("https://h/videos/a/1/master.m3u8", m), "https://h/videos/a/1/audio/ja/index.m3u8")
        self.assertEqual(autosub.audio_url("https://h/m.m3u8", "#EXTM3U"), "https://h/m.m3u8")

    def test_vietnamese_skips_gemini(self):
        def boom(*a):
            raise AssertionError("không được gọi Gemini")
        self.assertEqual(autosub.choose("vi", self.cues, "k", boom)[1:], ("vi", "Tiếng Việt"))

    def test_translate_keeps_times(self):
        out, lang, _ = autosub.choose("ja", self.cues, "k", lambda k, ls, ctx: {i: f"câu {i}" for i, _ in ls})
        self.assertEqual((lang, out[129]), ("vi", (258.0, 259.5, "câu 129")))

    def test_one_blocked_part_keeps_original(self):
        def call(k, ls, ctx):
            if any(i == 7 for i, _ in ls):
                raise autosub.Fail("bị chặn")
            return {i: "ok" for i, _ in ls}
        out, lang, _ = autosub.choose("en", self.cues, "k", call)
        self.assertEqual((lang, out[7][2], out[100][2]), ("vi", "line 7", "ok"))

    def test_context_carries_previous_lines(self):
        seen = []
        def call(k, ls, ctx):
            seen.append(ctx)
            return {i: f"câu {i}" for i, _ in ls}
        autosub.choose("ja", self.cues, "k", call)
        self.assertEqual((seen[0], seen[1][-1]), ([], ("line 59", "câu 59")))
        self.assertIn("câu 59", autosub.build_prompt([(60, "line 60")], seen[1]))

    def test_engine_falls_back_to_groq(self):
        seen = []
        def gem(k, ls, ctx, models):
            seen.append(models[0])
            raise autosub.Fail("503")
        old = autosub.gemini, autosub.groq
        autosub.gemini, autosub.groq = gem, lambda k, ls, ctx: {i: "ok" for i, _ in ls}
        try:
            call, used = autosub.engine("auto", "g", "q")
            call(None, [(0, "a")])
            call(None, [(1, "b")])
        finally:
            autosub.gemini, autosub.groq = old
        self.assertEqual((len(seen), used), (len(autosub.MODELS), {autosub.GROQ_MODEL: 2}))
        self.assertEqual(autosub.order("groq")[0], autosub.GROQ_MODEL)
        self.assertEqual(autosub.order("flash")[:2], ["gemini-3.8-flash", "gemini-helium"])

    def test_groq_cues_drop_silence(self):
        segs = [{"start": 0, "end": 1, "text": " hi "}, {"start": 1, "end": 2, "text": "x", "no_speech_prob": 0.9, "avg_logprob": -2}]
        self.assertEqual(autosub.groq_cues(segs), [(0.0, 1.0, "hi")])

    def test_all_fail_or_no_key_gives_original(self):
        def fail(*a):
            raise autosub.Fail("x")
        def bad_key(*a):
            raise autosub.NoKey("x")
        for key, call in (("k", fail), ("k", bad_key), ("", fail)):
            out, lang, _ = autosub.choose("ko", self.cues, key, call)
            self.assertEqual((lang, out), ("ko", self.cues))


if __name__ == "__main__":
    unittest.main()

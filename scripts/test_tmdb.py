import meta

L = {}
meta.apply(L, "a", {"tmdb": {"id": 603, "type": "movie", "season": 2}}, "A")
assert L["a"]["tmdb"] == {"id": 603, "type": "movie"}
meta.apply(L, "a", {"tmdb": {"id": "x", "type": "movie"}})
assert L["a"]["tmdb"]["id"] == 603
meta.apply(L, "a", {"tmdb": None})
assert "tmdb" not in L["a"]
meta.apply(L, "b", {"tmdb": {"id": 1, "type": "tv", "season": 1}}, "B", "sensitive")
assert "tmdb" not in L["b"]
print("OK")

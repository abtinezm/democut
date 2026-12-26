"""The content-addressed cache that makes a re-render after a small tweak fast."""

from __future__ import annotations

from pathlib import Path

from tests.helpers import TempDirCase

from democut import cache as cache_module


class ContentKeyTests(TempDirCase):
    def test_the_same_payload_hashes_the_same(self):
        payload = {"scene": {"id": "hook", "voice": "Bonjour"}, "preset": {"a": 1}}
        self.assertEqual(cache_module.content_key(payload), cache_module.content_key(payload))

    def test_key_order_does_not_matter(self):
        first = {"a": 1, "b": 2}
        second = {"b": 2, "a": 1}
        self.assertEqual(cache_module.content_key(first), cache_module.content_key(second))

    def test_a_changed_value_changes_the_key(self):
        first = cache_module.content_key({"voice": "Bonjour"})
        second = cache_module.content_key({"voice": "Bonjour !"})
        self.assertNotEqual(first, second)

    def test_accents_are_hashed_consistently(self):
        payload = {"voice": "à l'écran : 100 % — ça marche"}
        self.assertEqual(cache_module.content_key(payload), cache_module.content_key(payload))


class RenderCacheTests(TempDirCase):
    def test_a_miss_then_a_hit(self):
        cache = cache_module.RenderCache(Path(self.tmp) / "cache")
        source = Path(self.path("segment.bin"))
        source.write_bytes(b"hello world")
        destination = Path(self.path("out.bin"))

        self.assertFalse(cache.fetch("segments", "hook", "key1", ".bin", destination))
        cache.store("segments", "hook", "key1", ".bin", source)

        self.assertTrue(cache.fetch("segments", "hook", "key1", ".bin", destination))
        self.assertEqual(destination.read_bytes(), b"hello world")
        self.assertEqual(cache.hits, 1)
        self.assertEqual(cache.misses, 1)

    def test_a_different_key_is_a_separate_slot(self):
        cache = cache_module.RenderCache(Path(self.tmp) / "cache")
        source = Path(self.path("segment.bin"))
        source.write_bytes(b"v1")
        cache.store("segments", "hook", "key1", ".bin", source)

        destination = Path(self.path("out.bin"))
        self.assertFalse(cache.fetch("segments", "hook", "key2", ".bin", destination))

    def test_disabled_cache_never_hits(self):
        cache = cache_module.RenderCache(Path(self.tmp) / "cache", enabled=False)
        source = Path(self.path("segment.bin"))
        source.write_bytes(b"hello")
        cache.store("segments", "hook", "key1", ".bin", source)

        destination = Path(self.path("out.bin"))
        self.assertFalse(cache.fetch("segments", "hook", "key1", ".bin", destination))
        self.assertFalse((Path(self.tmp) / "cache").exists())

    def test_no_root_behaves_like_disabled(self):
        cache = cache_module.RenderCache(None)
        self.assertFalse(cache.enabled)
        destination = Path(self.path("out.bin"))
        self.assertFalse(cache.fetch("segments", "hook", "key1", ".bin", destination))

    def test_store_is_atomic_no_tmp_left_behind(self):
        cache = cache_module.RenderCache(Path(self.tmp) / "cache")
        source = Path(self.path("segment.bin"))
        source.write_bytes(b"hello")
        cache.store("segments", "hook", "key1", ".bin", source)
        leftovers = list((Path(self.tmp) / "cache" / "segments").glob("*.tmp"))
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    import unittest

    unittest.main()

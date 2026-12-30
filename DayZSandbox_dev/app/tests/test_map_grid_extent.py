"""Regression: the grid uses the known live extent even without its image."""
import json
import types
from pathlib import Path

from tools.mapa_satelite import encode_png
from . import test_server as ts
from .test_server_web import cookie_header, login, raw


class TestMissingMapExtent(ts.Base):
    def setUp(self):
        super().setUp()
        self.map_dir = Path(self.env.dir) / "maps"
        self.map_dir.mkdir()
        self.env.backend.map_dir = str(self.map_dir)
        self.write_world("chernarusplus", 15360)

    def write_world(self, world, size, malformed=False):
        meta = {"world_size_m": size, "px": 4, "m_per_px": size / 4}
        (self.map_dir / f"{world}.json").write_text(
            "{" if malformed else json.dumps(meta), encoding="utf-8"
        )
        (self.map_dir / f"{world}.png").write_bytes(
            encode_png(4, 4, bytes([30, 60, 90] * 16))
        )
        return meta

    def live(self, size, lost=False):
        peer = {"map": "enoch", "world_size": size, "lost": lost}
        self.env.backend.bridge = types.SimpleNamespace(
            peers={"server": peer}, shutdown=lambda: None
        )

    def get(self, path="/api/map"):
        _, _, _, sid, _ = login(self.env)
        status, _, _, meta = raw(
            self.env, "GET", path, headers={"Cookie": cookie_header(self.env, sid)}
        )
        return status, meta

    def assert_missing_extent(self, size):
        status, meta = self.get()
        self.assertEqual((status, meta["code"], meta["ok"]), (404, "map_missing", False))
        if size is None:
            self.assertNotIn("world_size_m", meta)
        else:
            self.assertEqual(meta.get("world_size_m"), size)

    def test_known_extent_when_another_world_has_imagery(self):
        self.live(12800)
        self.assert_missing_extent(12800)
        status, meta = self.get("/api/map/image")
        self.assertEqual((status, meta["code"]), (404, "map_missing"))
        self.assertNotIn("world_size_m", meta)

    def test_known_extent_when_live_world_metadata_cannot_be_read(self):
        self.live(12800)
        self.write_world("enoch", 12800, malformed=True)
        self.assert_missing_extent(12800)

    def test_known_extent_when_map_directory_not_configured(self):
        self.live(12800)
        self.env.backend.map_dir = None
        self.assert_missing_extent(12800)

    def test_absent_lost_or_invalid_peer_size_is_not_invented(self):
        self.env.backend.map_world = "enoch"
        self.assert_missing_extent(None)
        self.live(12800, lost=True)
        self.assert_missing_extent(None)
        for size in (None, 0, -1, True, float("nan"), float("inf"), "12800"):
            with self.subTest(size=size):
                self.live(size)
                self.assert_missing_extent(None)

    def test_existing_success_response_unchanged(self):
        self.live(12800)
        expected = self.write_world("enoch", 12800)
        self.assertEqual(self.get(), (200, expected))
        self.env.backend.bridge = None
        expected = self.write_world("chernarusplus", 15360)
        self.assertEqual(self.get(), (200, expected))

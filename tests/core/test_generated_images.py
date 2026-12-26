"""生成图片落盘目录的路径边界与清理行为。"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from utils.media import generated_images as generated_mod


class _FakeFile:
    def __init__(self, name: str, mtime: float, *, broken: bool = False):
        self.name = name
        self.mtime = mtime
        self.broken = broken
        self.unlinked = False

    def is_file(self) -> bool:
        return True

    def stat(self):
        if self.broken:
            raise FileNotFoundError(self.name)
        return SimpleNamespace(st_mtime=self.mtime)

    def unlink(self) -> None:
        self.unlinked = True


class _FakeDirectory:
    def __init__(self, files):
        self.files = files

    def iterdir(self):
        return list(self.files)


class TestGeneratedImagePaths(unittest.TestCase):
    def test_resolve_accepts_file_inside_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "a.png"
            image.write_bytes(b"png")
            with patch.object(generated_mod, "_BASE_DIR", root):
                resolved = generated_mod.resolve_generated_image(image)
        self.assertEqual(resolved, image.resolve())

    def test_resolve_rejects_missing_or_outside_file(self):
        with (
            tempfile.TemporaryDirectory() as allowed,
            tempfile.TemporaryDirectory() as outside,
        ):
            root = Path(allowed)
            outside_image = Path(outside) / "secret.png"
            outside_image.write_bytes(b"secret")
            with patch.object(generated_mod, "_BASE_DIR", root):
                self.assertIsNone(
                    generated_mod.resolve_generated_image(root / "missing.png")
                )
                self.assertIsNone(
                    generated_mod.resolve_generated_image(outside_image)
                )

    def test_save_returns_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(generated_mod, "_BASE_DIR", root):
                path = generated_mod.save_generated_image(b"png", ".png")
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.parent.resolve(), root.resolve())

    def test_prune_skips_file_removed_during_scan(self):
        files = [
            _FakeFile("old", 1.0),
            _FakeFile("vanished", 2.0, broken=True),
            _FakeFile("new", 3.0),
        ]
        with patch.object(generated_mod, "_MAX_FILES", 1):
            generated_mod._prune(_FakeDirectory(files))
        self.assertTrue(files[0].unlinked)
        self.assertFalse(files[1].unlinked)
        self.assertFalse(files[2].unlinked)


if __name__ == "__main__":
    unittest.main()

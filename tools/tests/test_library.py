import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library
import library_files as files


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "design"
        self.action = self.root / files.ACTION
        self.action.mkdir(parents=True)
        scope = patch.object(library, "ROOT", self.root)
        scope.start()
        self.addCleanup(scope.stop)

    def test_protect_sources_and_existing_exports(self):
        for name in ("new", "legacy"):
            (self.action / name).mkdir()
        for target in (self.base, self.root / "tmp", self.action / "new" / "out"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                files.external(self.root, target)
        self.assertEqual(files.external(self.root, self.base / "ok"), self.base / "ok")

    def test_no_existing_mount_is_replaced(self):
        for name in ("legacy", "new"):
            (self.action / name).mkdir()
        other = self.base / "other"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "replace"):
            library.mounts(other, None)
        self.assertTrue((self.action / "new").is_dir())

    def test_missing_source_is_an_error_even_on_success(self):
        with patch.object(library, "tool", return_value='{"missing_source": 2, "failed": 0}'):
            with self.assertRaisesRegex(ValueError, "Missing action"):
                library.views("action", "check")

    def test_reuse_submodules(self):
        for name in library.SUBMODULES:
            folder = self.root / name
            folder.mkdir(exist_ok=True)
            if name != "vibe":
                (folder / "local-edit").touch()
        with patch.object(library, "execute") as git:
            self.assertEqual(library.init_modules(), ["vibe"])
            git.assert_called_once_with("git", "submodule", "update", "--init", "--", "vibe")

    def test_publication_keeps_previous_tree_and_drops_stale_nodes(self):
        old, stage, backup = [self.base / n for n in ("old", "new", "previous")]
        old.mkdir()
        (old / "stale").touch()
        stage.mkdir()
        (stage / "fresh").touch()
        files.publish(stage, old, backup)
        self.assertTrue((old / "fresh").is_file())
        self.assertFalse((old / "stale").exists())
        self.assertTrue((backup / "stale").is_file())

    def test_rename_failure_restores_old_directory(self):
        old, stage, backup = [self.base / n for n in ("old", "new", "previous")]
        old.mkdir()
        (old / "original").touch()
        stage.mkdir()
        rename = Path.rename

        def fail_once(src, dst):
            if src == stage:
                raise PermissionError("test")
            return rename(src, dst)

        with patch.object(Path, "rename", fail_once), self.assertRaises(PermissionError):
            files.publish(stage, old, backup)
        self.assertTrue((old / "original").exists())
        self.assertFalse(backup.exists())

    def test_clothing_refuses_empty_generation(self):
        folder = self.root / files.CLOTHING
        folder.mkdir()
        with self.assertRaisesRegex(ValueError, "No clothing"):
            files.check_clothing(folder)

    def test_portable_copies_unclassified_actions_and_public_files_only(self):
        out = self.base / "standalone"
        (out / files.ACTION / "pn_one" / "entry").mkdir(parents=True)
        rows = [{"source": "new/test", "dest": "pn_one/entry"}]
        for name, value in (("category_view_manifest", {"items": rows}),
                            ("legacy_category_view_manifest", {"items": []}),
                            ("legacy_manifest", {"groups": []})):
            (self.action / (name + ".json")).write_text(json.dumps(value))
        for name in ("test", "not-classified"):
            node = self.action / "new" / name
            node.mkdir(parents=True)
            (node / "tags.txt").write_text("current")
            (node / "meta.yaml").write_text("kind: action")
            (node / "history.lnk").touch()
            (node / "private.md").touch()
        self.assertEqual(files.action_files(self.action, out / files.ACTION, False), 2)
        self.assertEqual((out / files.ACTION / "pn_one/entry/meta.yaml").read_text(), "kind: action")
        self.assertTrue((out / files.ACTION / "new/not-classified/tags.txt").exists())
        self.assertFalse(list(out.rglob("*.lnk")) + list(out.rglob("*.md")))

    def test_reject_directory_link_in_physical_tree(self):
        source = self.base / "source"
        source.mkdir()
        (source / "data").touch()
        link = self.root / "fake"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(source), str(link))
        else:
            link.symlink_to(source, target_is_directory=True)
        try:
            with self.assertRaisesRegex(ValueError, "link"):
                list(files.tree(self.root))
        finally:
            if link.is_symlink():
                link.unlink()
            else:
                link.rmdir()
        self.assertTrue((source / "data").is_file())


    def test_backslash_paths_in_windows_manifests(self):
        row = {"source": r"legacy\src", "dest": r"pn_legacy_one\entry"}
        for name, value in (("category_view_manifest", {"items": []}),
                            ("legacy_category_view_manifest", {"items": [row]}),
                            ("legacy_manifest", {"groups": []})):
            (self.action / (name + ".json")).write_text(json.dumps(value))
        self.assertEqual(list(files.action_rows(self.action)), [("legacy/src", "pn_legacy_one/entry")])

    def test_preview_link_outside_action_sources_not_packaged(self):
        outside = self.base / "outside.png"
        outside.write_bytes(b"not an asset")
        for name in (files.ARTIST, files.VIBE, files.CLOTHING):
            (self.root / name).mkdir()
        try:
            (self.root / files.CLOTHING / "image.png").symlink_to(outside)
        except OSError as exc:
            self.skipTest(str(exc))
        with patch.object(files, "action_files"), self.assertRaisesRegex(ValueError, "External preview"):
            files.materialize(self.root, self.base / "package", True)
        self.assertFalse((self.base / "package" / files.CLOTHING / "image.png").exists())

    def test_occupied_output_is_not_replaced_even_if_created_late(self):
        source, target = self.base / "stage", self.base / "published"
        source.mkdir()
        target.mkdir()
        (target / "mine").write_text("user")
        with self.assertRaises(ValueError):
            files.publish(source, target)
        self.assertEqual((target / "mine").read_text(), "user")

    def test_check_reports_other_libraries_when_one_fails(self):
        def check_one(key):
            if key == "character":
                raise ValueError("pending edits")
            return {"checked": True}

        with patch.object(library, "check_one", check_one):
            result = library.check_all(None)
        self.assertEqual(result["character"], {"error": "pending edits"})
        self.assertEqual(len(result), 6)
        self.assertTrue(result["clothing"]["checked"])


if __name__ == "__main__":
    unittest.main()

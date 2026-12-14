"""ビルドmanifestの内容と安定性。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tools.write_build_manifest as manifest


class TestBuildManifest(unittest.TestCase):
    def test_records_environment_and_lock_hashes_without_machine_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "requirements.lock").write_text("numpy==2.4.2\n", encoding="utf-8")
            (root / "requirements-build.txt").write_text("-r requirements.lock\n", encoding="utf-8")
            dist = type("Distribution", (), {
                "metadata": {"Name": "Example-Package"},
                "version": "1.2.3",
            })()
            with (
                patch.object(manifest.metadata, "distributions", return_value=[dist]),
                patch.object(manifest.metadata, "version", return_value="26.3.1"),
                patch.object(manifest, "_commit", return_value="a" * 40),
            ):
                result = manifest.create_manifest(root)
                output = root / "build" / "build-manifest.json"
                manifest.write_manifest(output, root)
            serialized = output.read_text(encoding="utf-8")
            decoded = json.loads(serialized)

        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(result["source_commit"], "a" * 40)
        self.assertEqual(result["pip_version"], "26.3.1")
        self.assertEqual(result["installed_packages"], [{"name": "Example-Package", "version": "1.2.3"}])
        self.assertEqual(set(result["lockfiles"]), {"requirements.lock", "requirements-build.txt"})
        self.assertEqual(decoded, result)
        self.assertFalse(result["reproducibility"]["bit_for_bit_binary_reproducibility_claimed"])
        self.assertNotIn(temporary, serialized)

    def test_missing_required_lockfile_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "requirements.lock").write_text("example==1.0\\n", encoding="utf-8")
            with self.assertRaisesRegex(FileNotFoundError, "requirements-build.txt"):
                manifest.create_manifest(root)

    def test_manifest_is_written_outside_the_distribution_folder(self) -> None:
        self.assertEqual(manifest.OUTPUT, manifest.ROOT / "build" / "build-manifest.json")
        self.assertNotEqual(manifest.OUTPUT.parent, manifest.ROOT / "dist")

    def test_missing_git_metadata_is_allowed(self) -> None:
        with patch.object(manifest, "_commit", return_value=None):
            result = manifest.create_manifest(Path("."))
        self.assertIsNone(result["source_commit"])


if __name__ == "__main__":
    unittest.main()

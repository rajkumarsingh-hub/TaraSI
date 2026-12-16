import hashlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fetch_llama_runtime.py"
SPEC = importlib.util.spec_from_file_location("fetch_llama_runtime", SCRIPT)
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)

STAGE_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "stage_windows_llama_runtime.py"
STAGE_SPEC = importlib.util.spec_from_file_location("stage_windows_llama_runtime", STAGE_SCRIPT)
STAGE = importlib.util.module_from_spec(STAGE_SPEC)
STAGE_SPEC.loader.exec_module(STAGE)


class RuntimePackagingTests(unittest.TestCase):
    def test_model_supervisor_imports_without_the_legacy_qt_runtime(self):
        code = """import sys
class BlockQt:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'PySide6' or fullname.startswith('PySide6.'):
            raise AssertionError('model supervisor imported the legacy Qt runtime')
sys.meta_path.insert(0, BlockQt())
import tara.runtime
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_windows_portable_build_stages_runtime_next_to_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            source = repo / "src-tauri" / "resources" / "llama"
            source.mkdir(parents=True)
            (source / "llama-server.exe").write_bytes(b"verified server")
            (source / "runtime.dll").write_bytes(b"runtime dependency")
            release_dir = repo / "src-tauri" / "target" / "release"

            staged_server = STAGE.stage_runtime(repo, release_dir)

            self.assertEqual(staged_server, release_dir / "llama" / "llama-server.exe")
            self.assertEqual(staged_server.read_bytes(), b"verified server")
            self.assertEqual((staged_server.parent / "runtime.dll").read_bytes(), b"runtime dependency")

    def test_windows_archive_without_project_license_gets_verified_upstream_license(self):
        archive_bytes = io.BytesIO()
        with zipfile.ZipFile(archive_bytes, "w") as archive:
            archive.writestr("llama-server.exe", b"server")
            archive.writestr("LICENSE-LLVM-OpenMP", b"openmp notice")
        license_bytes = b"pinned llama.cpp MIT license"

        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            cache = repo / "src-tauri" / "target" / "llama-runtime"
            cache.mkdir(parents=True)
            filename = "llama-b13098-bin-win-cpu-arm64.zip"
            (cache / filename).write_bytes(archive_bytes.getvalue())
            resource_root = repo / "src-tauri" / "resources" / "llama"
            resource_root.mkdir(parents=True)
            (resource_root / "README.txt").write_text("Tara resource marker", encoding="utf-8")
            (resource_root / "stale-runtime-file").write_text("stale", encoding="utf-8")
            archive_hash = hashlib.sha256(archive_bytes.getvalue()).hexdigest()
            license_hash = hashlib.sha256(license_bytes).hexdigest()
            with mock.patch.dict(RUNTIME.ASSETS, {("Windows", "ARM64"): (filename, archive_hash, "zip")}), \
                 mock.patch.object(RUNTIME.platform, "system", return_value="Windows"), \
                 mock.patch.object(RUNTIME.platform, "machine", return_value="ARM64"), \
                 mock.patch.object(RUNTIME, "UPSTREAM_LICENSE_SHA256", license_hash), \
                 mock.patch.object(RUNTIME.urllib.request, "urlopen", return_value=mock.mock_open(read_data=license_bytes).return_value):
                executable = RUNTIME.fetch_runtime(repo)

            self.assertTrue(executable.is_file())
            resource_root = executable.parent
            self.assertEqual((resource_root / "LICENSE").read_bytes(), license_bytes)
            self.assertEqual((resource_root / "LICENSE-LLVM-OpenMP").read_bytes(), b"openmp notice")
            self.assertEqual((resource_root / "README.txt").read_text(encoding="utf-8"), "Tara resource marker")
            self.assertFalse((resource_root / "stale-runtime-file").exists())
            self.assertTrue((resource_root / ".tara-runtime-sha256").is_file())


if __name__ == "__main__":
    unittest.main()

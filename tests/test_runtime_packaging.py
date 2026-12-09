import hashlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fetch_llama_runtime.py"
SPEC = importlib.util.spec_from_file_location("fetch_llama_runtime", SCRIPT)
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)


class RuntimePackagingTests(unittest.TestCase):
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
            self.assertTrue((resource_root / ".tara-runtime-sha256").is_file())


if __name__ == "__main__":
    unittest.main()

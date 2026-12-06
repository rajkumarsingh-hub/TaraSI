import base64
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara.media_library import MediaLibrary, media_kind, safe_filename
from tara.artifacts import stage_artifact

PNG = (Path(__file__).resolve().parents[1] / "tara" / "web" / "tara-logo.png").read_bytes()


class MediaLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "studio-media"
        self.library = MediaLibrary(self.root)
        self.addCleanup(self.library.close)

    def test_uploaded_and_generated_media_are_separately_grouped_in_insertion_order(self):
        uploaded_first = self.library.add_bytes(PNG, "first.png", "image/png", "uploaded")
        generated_first = self.library.add_bytes(PNG, "generated.png", "image/png", "generated")
        uploaded_second = self.library.add_bytes(PNG, "second.png", "image/png", "uploaded")
        result = self.library.list("image")
        self.assertEqual([item["id"] for item in result["uploaded"]], [uploaded_first["id"], uploaded_second["id"]])
        self.assertEqual([item["filename"] for item in result["generated"]], ["generated.png"])
        self.assertEqual(result["uploaded"][0]["thumbnail_url"], f"/api/media/{uploaded_first['id']}/content?thumbnail=1")
        self.assertLess(uploaded_first["created_at"], generated_first["created_at"])

    def test_image_upload_creates_small_thumbnail_and_original_content(self):
        item = self.library.add_bytes(PNG, "photo.png", "image/png")
        original = self.library.locate(item["id"])
        thumbnail = self.library.locate(item["id"], thumbnail=True)
        self.assertEqual(original[1], "image/png")
        self.assertEqual(original[0].read_bytes(), PNG)
        self.assertEqual(thumbnail[1], "image/jpeg")
        self.assertTrue(thumbnail[0].read_bytes().startswith(b"\xff\xd8"))
        self.assertEqual((item["width"], item["height"]), (284, 292))
        self.assertEqual(item["aspect_ratio"], "284:292")

    def test_video_uses_detected_orientation_and_poster_thumbnail(self):
        with mock.patch.object(MediaLibrary, "_video_metadata", return_value=("9:16", 1080, 1920, b"poster")):
            item = self.library.add_bytes(b"video-bytes", "portrait.mp4", "video/mp4")
        self.assertEqual(item["aspect_ratio"], "9:16")
        self.assertEqual((item["width"], item["height"]), (1080, 1920))
        self.assertEqual(self.library.locate(item["id"], thumbnail=True)[0].read_bytes(), b"poster")
        self.assertEqual(self.library.list("video")["uploaded"][0]["filename"], "portrait.mp4")

    def test_media_index_and_files_survive_reopening(self):
        item = self.library.add_bytes(PNG, "saved.png", "image/png")
        self.library.close()
        reopened = MediaLibrary(self.root)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.list("image")["uploaded"][0]["id"], item["id"])
        self.assertEqual(reopened.locate(item["id"])[0].read_bytes(), PNG)

    def test_rename_trash_restore_and_permanent_delete(self):
        item = self.library.add_bytes(PNG, "portrait.png", "image/png")
        original = self.library.locate(item["id"])[0]
        thumbnail = self.library.locate(item["id"], thumbnail=True)[0]
        renamed = self.library.rename(item["id"], "renamed.png")
        self.assertEqual(renamed["filename"], "renamed.png")
        with self.assertRaisesRegex(ValueError, "extension"):
            self.library.rename(item["id"], "renamed.mp4")
        self.library.move_to_bin(item["id"])
        self.assertEqual(self.library.list("image")["uploaded"], [])
        self.assertEqual(self.library.list("bin")["items"][0]["filename"], "renamed.png")
        self.assertEqual(self.library.locate(item["id"])[0], original)
        self.library.restore(item["id"])
        self.assertEqual(self.library.list("image")["uploaded"][0]["filename"], "renamed.png")
        self.library.move_to_bin(item["id"])
        self.library.delete_permanently(item["id"])
        self.assertFalse(original.exists())
        self.assertFalse(thumbnail.exists())
        self.assertEqual(self.library.list("bin")["items"], [])

    def test_permanent_delete_requires_temporary_bin(self):
        item = self.library.add_bytes(PNG, "keep.png", "image/png")
        with self.assertRaisesRegex(ValueError, "Temporary Bin"):
            self.library.delete_permanently(item["id"])

    def test_generated_path_registration_and_missing_or_unsupported_paths(self):
        image = Path(self.temporary.name) / "made.png"
        image.write_bytes(PNG)
        registered = self.library.add_path(image, "made.png", "image", "generated")
        self.assertEqual(registered["source"], "generated")
        self.assertIsNone(self.library.add_path(image.with_name("missing.png")))
        text = Path(self.temporary.name) / "notes.txt"
        text.write_text("not media")
        self.assertIsNone(self.library.add_path(text))

    def test_generated_image_staging_registers_a_durable_library_copy(self):
        import tara.artifacts as artifacts
        import tara.media_library as media_module
        source = Path(self.temporary.name) / "generated.png"
        source.write_bytes(PNG)
        staging = Path(self.temporary.name) / "staging"
        data_root = Path(self.temporary.name) / "tara-data"
        with mock.patch.object(artifacts, "ARTIFACT_DIR", staging), mock.patch.object(media_module, "DATA_DIR", data_root):
            token = stage_artifact(source, "generated.png", "image")
        self.assertEqual(len(token), 32)
        generated = MediaLibrary(data_root / "media-library")
        self.addCleanup(generated.close)
        item = generated.list("image")["generated"][0]
        self.assertEqual(item["filename"], "generated.png")
        self.assertEqual(generated.locate(item["id"])[0].read_bytes(), PNG)

    def test_chat_attachments_store_valid_images_and_skip_other_or_malformed_files(self):
        attachments = [
            {"name": "chat.png", "mime_type": "image/png", "data_base64": base64.b64encode(PNG).decode()},
            {"name": "clip.pdf", "mime_type": "application/pdf", "data_base64": "AA=="},
            {"name": "bad.jpg", "mime_type": "image/jpeg", "data_base64": "invalid!"},
            "not-a-file-record",
        ]
        added = self.library.add_chat_attachments(attachments)
        self.assertEqual([row["filename"] for row in added], ["chat.png"])
        self.assertEqual(len(self.library.list("image")["uploaded"]), 1)

    def test_rejects_empty_bytes_and_corrupt_raster_images(self):
        with self.assertRaisesRegex(ValueError, "non-empty"):
            self.library.add_bytes(b"", "empty.png", "image/png")
        with self.assertRaisesRegex(ValueError, "could not be decoded"):
            self.library.add_bytes(b"not png", "broken.png", "image/png")

    def test_size_type_and_source_validation(self):
        with mock.patch("tara.media_library.MAX_MEDIA_BYTES", 3):
            with self.assertRaisesRegex(ValueError, "512 MB"):
                self.library.add_bytes(b"1234", "large.png", "image/png")
        self.assertIsNone(self.library.add_bytes(b"x", "archive.zip", "application/zip"))
        self.assertIsNone(self.library.add_bytes(b"x", "bad.png", "video/mp4"))
        with self.assertRaisesRegex(ValueError, "source must"):
            self.library.add_bytes(PNG, "source.png", "image/png", "remote")

    def test_kind_detection_safe_filename_and_bad_list_kind(self):
        self.assertEqual(safe_filename("../unsafe\\portrait.jpg"), "portrait.jpg")
        self.assertEqual(media_kind("clip.MOV", "video/quicktime"), "video")
        self.assertIsNone(media_kind("x.svg", "image/svg+xml"))
        with self.assertRaisesRegex(ValueError, "Choose Images or Videos"):
            self.library.list("audio")

    def test_video_metadata_falls_back_when_probe_is_missing_or_invalid(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(MediaLibrary._video_metadata(self.root / "unknown.mp4", self.root / "thumb.jpg"), ("16:9", None, None, b""))
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout="unknown", returncode=1)):
            self.assertEqual(MediaLibrary._video_metadata(self.root / "unknown.mp4", self.root / "thumb.jpg")[0], "16:9")

    def test_video_metadata_reads_landscape_dimensions_and_poster(self):
        def run(command, **kwargs):
            if command[0] == "ffprobe":
                return mock.Mock(stdout="1920x1080", returncode=0)
            Path(command[-1]).write_bytes(b"poster")
            return mock.Mock(returncode=0)
        with mock.patch("subprocess.run", side_effect=run):
            result = MediaLibrary._video_metadata(self.root / "source.mp4", self.root / "thumb.jpg")
        self.assertEqual(result, ("16:9", 1920, 1080, b"poster"))

    def test_video_metadata_handles_timeout_and_removes_partial_poster(self):
        poster = self.root / "thumb.jpg"
        poster.write_bytes(b"partial")
        with mock.patch("subprocess.run", side_effect=__import__("subprocess").TimeoutExpired("ffprobe", 5)):
            self.assertEqual(MediaLibrary._video_metadata(self.root / "source.mp4", poster), ("16:9", None, None, b""))
        self.assertFalse(poster.exists())

    def test_image_thumbnail_reports_sips_decode_and_timeout_errors(self):
        with mock.patch("tara.media_library.subprocess.run", return_value=mock.Mock(returncode=1, stdout="")):
            with self.assertRaisesRegex(ValueError, "could not be decoded"):
                self.library.add_bytes(PNG, "broken.png", "image/png")
        with mock.patch("tara.media_library.subprocess.run", side_effect=__import__("subprocess").TimeoutExpired("sips", 5)):
            with self.assertRaisesRegex(ValueError, "in time"):
                self.library.add_bytes(PNG, "slow.png", "image/png")

    def test_path_size_and_chat_empty_attachment_are_skipped(self):
        source = self.root / "oversized.mp4"
        source.write_bytes(b"1234")
        with mock.patch("tara.media_library.MAX_MEDIA_BYTES", 3):
            self.assertIsNone(self.library.add_path(source))
        added = self.library.add_chat_attachments([{"name": "empty.png", "mime_type": "image/png", "data_base64": ""}])
        self.assertEqual(added, [])

    def test_locate_rejects_bad_ids_and_missing_thumbnails(self):
        self.assertIsNone(self.library.locate("../../etc/passwd"))
        item = self.library.add_bytes(PNG, "file.png", "image/png")
        with mock.patch.object(Path, "is_file", return_value=False):
            self.assertIsNone(self.library.locate(item["id"]))


if __name__ == "__main__":
    unittest.main()

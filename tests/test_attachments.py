import base64
import io
import shutil
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tara import attachments


def payload(name: str, data: bytes, mime_type: str = "") -> dict[str, str]:
    return {
        "name": name,
        "mime_type": mime_type,
        "data_base64": base64.b64encode(data).decode("ascii"),
    }


class AttachmentPreparationTests(unittest.TestCase):
    def test_empty_input_and_invalid_container(self):
        self.assertEqual(attachments.prepare_attachments(None), [])
        with self.assertRaisesRegex(ValueError, "no more than 8"):
            attachments.prepare_attachments({})
        with self.assertRaisesRegex(ValueError, "no more than 8"):
            attachments.prepare_attachments([{}] * 9)
        with self.assertRaisesRegex(ValueError, "invalid data"):
            attachments.prepare_attachments(["not an attachment"])

    def test_text_names_are_sanitized_and_json_is_pretty_printed(self):
        item = attachments.prepare_attachments([
            payload("../../notes.json", b'{"title":"hello","n":2}')
        ])[0]
        self.assertEqual(item["name"], "notes.json")
        self.assertEqual(item["kind"], "text")
        self.assertEqual(item["description"], "text")
        self.assertIn('\n  "title": "hello"', item["text"])
        self.assertNotIn("image_base64", item)

    def test_csv_falls_back_to_windows_encoding_and_normalizes_cells(self):
        item = attachments.prepare_attachments([
            payload("cafes.csv", b"name,city\r\nCaf\xe9,Montr\xe9al\r\n")
        ])[0]
        self.assertEqual(item["kind"], "text")
        self.assertEqual(item["description"], "tabular text")
        self.assertEqual(item["text"], "name\tcity\nCafé\tMontréal")

    def test_html_extracts_visible_text_and_preserves_block_boundaries(self):
        item = attachments.prepare_attachments([
            payload("page.html", b"<h1>Title</h1><p>Hello <b>there</b></p>")
        ])[0]
        self.assertIn("Title", item["text"])
        self.assertIn("Hello there", item["text"])
        self.assertNotIn("<b>", item["text"])

    def test_png_and_jpeg_are_passed_as_images_without_disk_persistence(self):
        png = b"\x89PNG\r\n\x1a\n" + b"pixels"
        jpeg = b"\xff\xd8\xff" + b"pixels"
        results = attachments.prepare_attachments([
            payload("drawing.bin", png), payload("photo.bin", jpeg)
        ])
        self.assertEqual([result["kind"] for result in results], ["image", "image"])
        self.assertEqual([result["mime_type"] for result in results], ["image/png", "image/jpeg"])
        self.assertEqual(base64.b64decode(results[0]["image_base64"]), png)
        self.assertEqual(base64.b64decode(results[1]["image_base64"]), jpeg)
        self.assertEqual([result["text"] for result in results], ["", ""])

    @unittest.skipUnless(shutil.which("sips"), "macOS sips is required for the image normalization integration check")
    def test_uncommon_image_normalization_uses_native_sips(self):
        logo = Path(__file__).resolve().parents[1] / "tara" / "web" / "tara-logo.png"
        normalized = attachments._normalize_image(logo.read_bytes())
        self.assertIsNotNone(normalized)
        image, mime_type = normalized
        self.assertEqual(mime_type, "image/png")
        self.assertTrue(image.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_unsupported_image_is_described_instead_of_sent_as_text(self):
        with patch.object(attachments, "_normalize_image", return_value=None):
            item = attachments.prepare_attachments([
                payload("scan.heic", b"not-a-decodable-image")
            ])[0]
        self.assertEqual(item["kind"], "unsupported")
        self.assertIn("could not be decoded", item["description"])
        self.assertEqual(item["image_base64"], "")

    def test_docx_extracts_paragraphs_and_bad_archive_returns_clear_error(self):
        xml = (b'<document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               b'<body><w:p><w:r><w:t>First</w:t></w:r></w:p>'
               b'<w:p><w:r><w:t>Second</w:t></w:r></w:p></body></document>')
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("word/document.xml", xml)
        item = attachments.prepare_attachments([payload("notes.docx", stream.getvalue())])[0]
        self.assertEqual(item["description"], "Word document text")
        self.assertEqual(item["text"], "First\nSecond")
        broken = attachments.prepare_attachments([payload("broken.docx", b"not a zip")])[0]
        self.assertEqual(broken["kind"], "unsupported")
        self.assertIn("could not be read", broken["description"])

    def test_xlsx_extracts_shared_and_inline_cells_and_handles_missing_shared_strings(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr(
                "xl/sharedStrings.xml",
                b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                b'<si><t>Shared value</t></si></sst>',
            )
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                b'<row><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>Inline value</t></is></c>'
                b'<c r="C1"><v>42</v></c></row></sheetData></worksheet>',
            )
        item = attachments.prepare_attachments([payload("data.xlsx", stream.getvalue())])[0]
        self.assertEqual(item["kind"], "text")
        self.assertEqual(item["description"], "spreadsheet cell data")
        self.assertIn("Shared value\tInline value\t42", item["text"])

        without_shared = io.BytesIO()
        with zipfile.ZipFile(without_shared, "w") as archive:
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                b'<row><c r="A1"><v>7</v></c></row></sheetData></worksheet>',
            )
        no_strings = attachments.prepare_attachments([payload("numbers.xlsx", without_shared.getvalue())])[0]
        self.assertEqual(no_strings["text"], "[sheet1]\n7")

        broken = attachments.prepare_attachments([payload("broken.xlsx", b"not a zip")])[0]
        self.assertEqual(broken["kind"], "unsupported")
        self.assertIn("could not be read", broken["description"])

    def test_pdf_reports_missing_local_extractor_and_unknown_types_are_not_extracted(self):
        with patch.object(attachments.shutil, "which", return_value=None):
            pdf = attachments.prepare_attachments([payload("report.pdf", b"pdf")])[0]
        self.assertEqual(pdf["kind"], "unsupported")
        self.assertIn("unavailable", pdf["description"])
        unknown = attachments.prepare_attachments([payload("archive.zip", b"zip")])[0]
        self.assertEqual(unknown["kind"], "unsupported")
        self.assertIn("cannot extract", unknown["description"])

    def test_base64_empty_and_size_bounds_fail_before_processing(self):
        with self.assertRaisesRegex(ValueError, "could not be read"):
            attachments.prepare_attachments([{"name": "bad.txt", "data_base64": "%%%"}])
        with self.assertRaisesRegex(ValueError, "between 1 byte"):
            attachments.prepare_attachments([payload("empty.txt", b"")])
        with patch.object(attachments, "MAX_ATTACHMENT_BYTES", 2):
            with self.assertRaisesRegex(ValueError, "Each attachment"):
                attachments.prepare_attachments([payload("large.txt", b"123")])
        with patch.object(attachments, "MAX_ATTACHMENT_BYTES", 3), patch.object(
            attachments, "MAX_TOTAL_ATTACHMENT_BYTES", 4
        ):
            with self.assertRaisesRegex(ValueError, "together must be no larger"):
                attachments.prepare_attachments([payload("a.txt", b"123"), payload("b.txt", b"45")])

    def test_extracted_text_is_clipped_to_safe_limit(self):
        with patch.object(attachments, "MAX_EXTRACTED_CHARS", 5):
            item = attachments.prepare_attachments([payload("large.txt", b"123456")])[0]
        self.assertEqual(item["text"], "12345\n[Attachment text truncated.]")


if __name__ == "__main__":
    unittest.main()

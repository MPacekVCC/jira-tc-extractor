import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import jira_tc_extractor as extractor


class ExtractionTests(unittest.TestCase):
    def test_description_and_generated_json_preserve_documents(self):
        description = {"type": "doc", "content": [
            {"type": "paragraph", "content": [
                {"type": "text", "text": "NOTE-TESC-3440"},
                {"type": "text", "text": "9523-01-9_extra.pdf"},
            ]},
            {"type": "paragraph", "content": [
                {"type": "text", "text": "VR CR NOTE_WPRR_34214674_01_7"},
                {"type": "hardBreak"},
                {"type": "text", "text": "NOTE-WPRR-34214677-01-1"},
            ]},
            {"type": "paragraph", "content": [
                {"type": "text", "text": "NOTE-TESC-34409523-01-009"},
            ]},
            {"type": "paragraph", "content": [
                {"type": "text", "text": "vr NOTE_WPRR_34214674_01_7"},
            ]},
        ]}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "ticket"
            with patch.object(extractor, "fetch_description", return_value=description):
                documents = extractor.extract_issue("test-123", output, "credentials.json")
                self.assertEqual(documents, [
                    {"doc_no": "34409523", "rev": "009", "sheet": "01"},
                    {"doc_no": "34214674", "rev": "007", "sheet": "01"},
                    {"doc_no": "34214677", "rev": "001", "sheet": "01"},
                ])
                metadata_file = output / "metadata.json"
                self.assertFalse(metadata_file.exists())
                metadata_file.write_text("existing", encoding="utf-8")
                extractor.extract_issue("test-123", output, "credentials.json")
                self.assertEqual(metadata_file.read_text(encoding="utf-8"), "existing")
            self.assertEqual(json.loads((output / "document.json").read_text(encoding="utf-8")), {
                "documents": documents,
                "metadata_documents": [
                    {"doc_no": "34409523", "rev": "009", "purpose": "Target",
                     "full_document_name": "NOTE-TESC-34409523-01-9"},
                    {"doc_no": "34214674", "rev": "007", "purpose": "VR",
                     "full_document_name": "NOTE_WPRR_34214674_01_7"},
                    {"doc_no": "34214674", "rev": "007", "purpose": "CR",
                     "full_document_name": "NOTE_WPRR_34214674_01_7"},
                    {"doc_no": "34409523", "rev": "009", "purpose": "Target",
                     "full_document_name": "NOTE-TESC-34409523-01-009"},
                ],
            })

    def test_distinct_sheets_and_invalid_descriptions(self):
        matches = extractor.document_matches("NOTE-ABC-123-01-2 NOTE-ABC-123-002-2 NOTE_ABC_123_01_002")
        self.assertEqual(extractor.documents_from_matches(matches), [
            {"doc_no": "123", "rev": "002", "sheet": "01"},
            {"doc_no": "123", "rev": "002", "sheet": "002"},
        ])
        for value in ("nothing here", "NOTE-SACA-123456789-01-2", "NOTE-SACA-12345678-01-1234",
                      {"type": "doc", "content": "invalid"}):
            with self.subTest(value=value), self.assertRaises(extractor.ExtractorError):
                extractor.document_matches(value)

    def test_fetch_description_uses_jira_issue_endpoint_and_rejects_bad_url(self):
        with tempfile.TemporaryDirectory() as directory:
            credentials = Path(directory) / "credentials.json"
            credentials.write_text(json.dumps({
                "jira_url": "https://example.invalid", "email": "user", "api_key": "token",
            }), encoding="utf-8")
            response = io.BytesIO(b'{"fields":{"description":"example"}}')
            with patch.object(extractor, "build_opener") as opener:
                opener.return_value.open.return_value = response
                self.assertEqual(extractor.fetch_description("TEST-123", credentials), "example")
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, "https://example.invalid/rest/api/3/issue/TEST-123?fields=description")
                self.assertEqual(request.get_header("Authorization"), "Basic dXNlcjp0b2tlbg==")
                self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], 60)
            credentials.write_text(json.dumps({
                "jira_url": "http://example.invalid", "email": "user", "api_key": "token",
            }), encoding="utf-8")
            with self.assertRaisesRegex(extractor.ExtractorError, "HTTPS"):
                extractor.fetch_description("TEST-123", credentials)

    def test_extract_issue_reads_default_private_json(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            credentials = root / "private.jira.json"
            with patch.object(extractor, "DEFAULT_CREDENTIALS", credentials), \
                    patch.object(extractor, "build_opener") as opener:
                with self.assertRaisesRegex(extractor.ExtractorError, "Cannot read Jira credentials"):
                    extractor.extract_issue("TEST-123", root / "output")
                opener.assert_not_called()
                credentials.write_text(json.dumps({
                    "jira_url": "https://example.invalid", "email": "user", "api_key": "token",
                }), encoding="utf-8")
                opener.return_value.open.return_value = io.BytesIO(
                    b'{"fields":{"description":"NOTE-ABC-123-01-2"}}'
                )
                self.assertEqual(extractor.extract_issue("TEST-123", root / "output"), [
                    {"doc_no": "123", "rev": "002", "sheet": "01"},
                ])
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.get_header("Authorization"), "Basic dXNlcjp0b2tlbg==")

    def test_cli_accepts_credentials_before_or_after_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            credentials = root / "credentials.json"
            credentials.write_text(json.dumps({
                "jira_url": "https://example.invalid", "email": "user", "api_key": "token",
            }), encoding="utf-8")
            output = root / "output"
            for arguments in (
                [str(credentials), "--output", str(output)],
                ["--output", str(output), str(credentials)],
                ["-o", str(output), str(credentials)],
            ):
                with self.subTest(arguments=arguments), \
                        patch.object(extractor.sys, "argv", ["jira_tc_extractor.py", "TEST-123", *arguments]), \
                        patch.object(extractor, "build_opener") as opener:
                    opener.return_value.open.return_value = io.BytesIO(
                        b'{"fields":{"description":"NOTE-ABC-123-01-2"}}'
                    )
                    self.assertEqual(extractor.main(), 0)
                    self.assertEqual(json.loads((output / "document.json").read_text(encoding="utf-8"))["documents"], [
                        {"doc_no": "123", "rev": "002", "sheet": "01"},
                    ])

    def test_cli_defaults_to_issue_key_directory_in_current_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path.cwd()
            try:
                os.chdir(directory)
                with patch.object(extractor.sys, "argv", ["jira_tc_extractor.py", "test-123"]), \
                        patch.object(extractor, "fetch_description", return_value="NOTE-ABC-123-01-2"):
                    self.assertEqual(extractor.main(), 0)
                output = Path(directory) / "TEST-123"
                self.assertEqual(json.loads((output / "document.json").read_text(encoding="utf-8"))["documents"], [
                    {"doc_no": "123", "rev": "002", "sheet": "01"},
                ])
                self.assertFalse((output / "metadata.json").exists())
            finally:
                os.chdir(original)

    def test_http_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            credentials = Path(directory) / "credentials.json"
            credentials.write_text(json.dumps({
                "jira_url": "https://example.invalid", "email": "user", "api_key": "token",
            }), encoding="utf-8")
            with patch.object(extractor, "build_opener") as opener:
                opener.return_value.open.side_effect = HTTPError("https://example.invalid", 403, "Forbidden", {}, None)
                with self.assertRaisesRegex(extractor.ExtractorError, "HTTP 403"):
                    extractor.fetch_description("TEST-123", credentials)

    def test_invalid_key_does_not_contact_jira(self):
        with patch.object(extractor, "fetch_description") as fetch:
            with self.assertRaisesRegex(extractor.ExtractorError, "Jira key"):
                extractor.extract_issue("../bad", ".", "credentials.json")
            fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()

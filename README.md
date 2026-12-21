# Jira Teamcenter extractor

Extract document data from a Jira Cloud issue description. Python 3 is required;
the extractor uses only the standard library.

```powershell
python .\jira_tc_extractor.py PROJECT-123
```

By default, the extractor creates a folder named after the uppercase Jira key
in the current working directory. Use `-o` or `--output` to select a different
output folder:

```powershell
python .\jira_tc_extractor.py PROJECT-123 -o "C:\output\PROJECT-123"
```

Copy `credentials.example.json` to `private.jira.json` beside the
extractor and fill in the `jira_url`, `email`, and `api_key` fields. The
extractor uses that file by default. To use a different file for one run,
provide its path as an optional positional argument, before or after `--output`:

```powershell
python .\jira_tc_extractor.py PROJECT-123 "C:\secure\credentials.json" --output "C:\output\PROJECT-123"
```

Keep this file private: it contains a plaintext token. The URL must be an
HTTPS Jira Cloud site URL without a path. The extractor reads the issue
description without following redirects.

The output directory receives `document.json` for the Teamcenter downloader
and `metadata.json` for review processing. Both files are replaced on each
successful extraction. At least one NOTE filename must be present.

Filenames have the form `NOTE-TYPE-DOCUMENT-SHEET-REVISION`, using `-` or `_`
separators. TYPE is three or four letters; document number, sheet and revision
are digits. The document number can have at most eight digits, and the revision
at most three; shorter revisions are padded with leading zeros. Optional
suffixes are ignored. Sheet values retain leading zeros. Duplicate document,
revision and sheet combinations produce one downloader entry.

`metadata.json` contains a `review_id` made from the ticket key without
non-alphanumeric characters followed by the UTC timestamp in
`YYYYMMDDHHMMSSmmm` format, and a `documents` array. Review IDs can collide
when runs occur in the same millisecond or sanitized ticket keys coincide.
Each entry contains `doc_no`, `rev`, `purpose` and `full_document_name`.
Non-WPRR documents have purpose `Target`; WPRR documents have purpose `VR`
and/or `CR` when the corresponding text appears on the same line, ignoring
case. Unlabeled WPRR documents are included in `document.json` but omitted
from metadata. Missing categories are allowed. Repeated occurrences of the
same name and purpose produce one metadata entry.

To use the Python API, call `extract_issue(key, output)`. An optional
`credentials_file` argument overrides the default private JSON path.
It writes both JSON files and returns the downloader document list. Failures
are raised as `ExtractorError`.

Run the focused tests with `python -m unittest test_jira_tc_extractor`.

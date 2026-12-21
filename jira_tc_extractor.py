import argparse
import base64
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_CREDENTIALS = Path(__file__).resolve().parent / "private.jira.json"
FILENAME = re.compile(
    r"(?<![A-Za-z0-9_])NOTE[-_](?P<type>[A-Za-z]{3,4})[-_]"
    r"(?P<number>[0-9]+)[-_](?P<sheet>[0-9]+)[-_](?P<revision>[0-9]+)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
BLOCKS = {"paragraph", "heading", "codeBlock", "blockquote", "listItem", "tableCell", "tableHeader"}


class ExtractorError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def description_text(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        raise ExtractorError("Jira returned a missing or unsupported description.")

    def render(node):
        if not isinstance(node, dict):
            raise ExtractorError("Jira returned an invalid description node.")
        node_type = node.get("type")
        if node_type == "text":
            text = node.get("text")
            if not isinstance(text, str):
                raise ExtractorError("Jira returned an invalid description text node.")
            return text
        if node_type == "hardBreak":
            return "\n"
        content = node.get("content", [])
        if not isinstance(content, list):
            raise ExtractorError("Jira returned invalid description content.")
        result = "".join(render(child) for child in content)
        return result + "\n" if node_type in BLOCKS else result

    return render(value)


def document_matches(description):
    matches = []
    for match in FILENAME.finditer(description_text(description)):
        number, revision = match.group("number", "revision")
        if len(number) > 8 or len(revision) > 3:
            raise ExtractorError("A NOTE filename has a document number longer than eight digits or a revision longer than three digits.")
        matches.append((match, number, revision.zfill(3)))
    if not matches:
        raise ExtractorError("No matching NOTE filenames were found in the Jira description.")
    return matches


def documents_from_matches(matches):
    documents = []
    seen = set()
    for match, number, revision in matches:
        identity = (number, revision, match.group("sheet"))
        if identity not in seen:
            seen.add(identity)
            documents.append({"doc_no": number, "rev": revision, "sheet": identity[2]})
    return documents


def create_metadata(key, matches):
    documents = []
    seen = set()
    for match, number, revision in matches:
        if match.group("type").upper() == "WPRR":
            text = match.string
            start = text.rfind("\n", 0, match.start()) + 1
            end = text.find("\n", match.end())
            line = text[start:end if end != -1 else len(text)].upper()
            purposes = [purpose for purpose in ("VR", "CR") if purpose in line]
        else:
            purposes = ["Target"]
        for purpose in purposes:
            name = match.group(0)
            identity = (name, purpose)
            if identity not in seen:
                seen.add(identity)
                documents.append({
                    "doc_no": number,
                    "rev": revision,
                    "purpose": purpose,
                    "full_document_name": name,
                })
    now = datetime.now(timezone.utc)
    timestamp = now.strftime("%Y%m%d%H%M%S") + f"{now.microsecond // 1000:03d}"
    return {"review_id": re.sub(r"[^A-Za-z0-9]", "", key) + timestamp, "documents": documents}


def fetch_description(key, credentials_file=None):
    if credentials_file is None:
        credentials_file = DEFAULT_CREDENTIALS
    try:
        credentials = json.loads(Path(credentials_file).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExtractorError("Cannot read Jira credentials. Check the file and its JSON syntax.") from exc
    if not isinstance(credentials, dict) or any(
        not isinstance(credentials.get(field), str) or not credentials[field].strip()
        for field in ("jira_url", "email", "api_key")
    ):
        raise ExtractorError("Jira credentials require jira_url, email and api_key.")
    url = urlsplit(credentials["jira_url"].strip())
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path not in ("", "/") or url.query or url.fragment):
        raise ExtractorError("jira_url must be an HTTPS Jira Cloud site URL without a path or embedded credentials.")
    secret = f'{credentials["email"].strip()}:{credentials["api_key"].strip()}'
    authorization = base64.b64encode(secret.encode("utf-8")).decode("ascii")
    request = Request(
        credentials["jira_url"].strip().rstrip("/") + "/rest/api/3/issue/"
        + quote(key, safe="") + "?fields=description",
        headers={"Authorization": "Basic " + authorization, "Accept": "application/json"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=60) as response:
            issue = json.load(response)
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise ExtractorError(f"Jira returned HTTP {status}; check the ticket key, credentials and access.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ExtractorError("Cannot reach Jira securely; check your network and trusted certificates.") from exc
    except (ValueError, UnicodeError) as exc:
        raise ExtractorError("Jira returned an invalid JSON response.") from exc
    if not isinstance(issue, dict) or not isinstance(issue.get("fields"), dict):
        raise ExtractorError("Jira returned an invalid issue response.")
    return issue["fields"].get("description")


def extract_issue(key, output, credentials_file=None):
    key = key.upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*-[0-9]+", key):
        raise ExtractorError("The Jira key must have the form PROJECT-123.")
    matches = document_matches(fetch_description(key, credentials_file))
    documents = documents_from_matches(matches)
    metadata = create_metadata(key, matches)
    output = Path(output)
    try:
        output.mkdir(parents=True, exist_ok=True)
        (output / "document.json").write_text(json.dumps(documents, indent=2) + "\n", encoding="utf-8")
        (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise ExtractorError("Cannot create the ticket folder or write document.json and metadata.json.") from exc
    return documents


def main():
    parser = argparse.ArgumentParser(description="Extract Teamcenter document data from a Jira issue.")
    parser.add_argument("key", help="Jira issue key, for example PROJECT-123")
    parser.add_argument("credentials", nargs="?", type=Path,
                        help="Jira credentials JSON file (default: private.jira.json beside the extractor)")
    parser.add_argument("-o", "--output", type=Path,
                        help="Directory for generated JSON files (default: Jira key in the current directory)")
    args = parser.parse_intermixed_args()
    output = args.output if args.output is not None else Path(args.key.upper())
    documents = extract_issue(args.key, output, args.credentials)
    print(f"Found {len(documents)} unique document(s).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ExtractorError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)

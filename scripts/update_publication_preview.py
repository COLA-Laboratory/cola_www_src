#!/usr/bin/env python3
"""Save rendered publication metadata for offline Hugo previews (no API calls)."""

import argparse
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path


class PublicationParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.pre = None
        self.text = ""
        self.citation = None
        self.papers = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "li":
            self.items.append({"keys": set(), "data": {}})
        if not self.items:
            return
        if tag == "pre" and attrs.get("id", "").startswith(("abstract-", "bib-")):
            self.pre = attrs["id"].split("-", 1)
            self.text = ""
        if tag == "span" and "pub-citation" in attrs.get("class", "").split():
            self.citation = ""

    def handle_data(self, text):
        if self.pre:
            self.text += text
        if self.citation is not None:
            self.citation += text

    def handle_endtag(self, tag):
        if tag == "pre" and self.pre:
            kind, key = self.pre
            self.items[-1]["keys"].add(key)
            field = "abstract" if kind == "abstract" else "bibtex"
            self.items[-1]["data"][field] = self.text.strip()
            self.pre = None
        if tag == "span" and self.citation is not None:
            match = re.search(r"Cited by\s+(\d+)", self.citation)
            if match and self.items:
                self.items[-1]["data"]["cited_by_count"] = int(match[1])
            self.citation = None
        if tag == "li" and self.items:
            item = self.items.pop()
            for key in item["keys"]:
                self.papers[key] = item["data"]


def main():
    root = Path(__file__).resolve().parents[1]
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("html", nargs="?", type=Path,
                     default=root / "public/docs/research/publications/index.html")
    cli.add_argument("--source-label", default="local Hugo production build")
    args = cli.parse_args()
    parser = PublicationParser()
    parser.feed(args.html.read_text())
    if not parser.papers:
        cli.error("No publication metadata found; the existing snapshot was not changed.")
    dois = {}
    markdown = (root / "content/docs/research/publications.md").read_text()
    for block in re.findall(r"{{<\s*paper_meta\s+(.*?)>}}", markdown, re.S):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', block))
        value = next((attrs.get(key) for key in (
            "slug", "doi", "metadata_doi", "lookup_title", "metadata_title",
            "bib_title", "source_label", "bib_key", "pdf_label"
        ) if attrs.get(key)), "paper-meta")
        key = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
        if key in parser.papers:
            for field in ("doi", "metadata_doi"):
                if attrs.get(field):
                    dois[attrs[field].lower()] = key
    snapshot = {
        "source": args.source_label,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "papers": parser.papers,
        "dois": dois,
    }
    output = root / "data/publication_preview.json"
    output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
    print(f"Saved {len(parser.papers)} papers and {len(dois)} DOI mappings to {output}")


if __name__ == "__main__":
    main()

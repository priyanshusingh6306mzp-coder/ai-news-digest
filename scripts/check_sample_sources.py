
"""Audit multi-source items in the committed edition."""
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.stdout.reconfigure(encoding="utf-8")


def walk(node, out):
    if isinstance(node, dict):
        urls = node.get("source_urls")
        if isinstance(urls, list) and len(urls) > 1:
            out.append(node)

        for value in node.values():
            walk(value, out)

    elif isinstance(node, list):
        for value in node:
            walk(value, out)


data = json.loads(
    Path("examples/edition.json").read_text(encoding="utf-8")
)

found = []
walk(data, found)

print(f"{len(found)} multi-source items")

for item in found:
    hosts = [urlparse(u).netloc for u in item["source_urls"]]
    flag = "SAME OUTLET" if len(set(hosts)) < len(hosts) else "ok"

    print(
        f"[{flag}] "
        f"{item.get('company') or item.get('person') or '?'}: "
        f"{hosts}"
    )

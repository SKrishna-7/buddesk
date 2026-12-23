"""Check published Bud Desk releases without sending device information."""
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

RELEASES_URL = "https://github.com/SKrishna-7/buddesk/releases"
API_URL = "https://api.github.com/repos/SKrishna-7/buddesk/releases?per_page=30"
CHECK_INTERVAL_SECONDS = 6 * 60 * 60


def available_update(root):
    # Installed bundles carry VERSION beside the app; Windows source runs
    # find it in the repository root.
    try:
        version_file = Path(root) / "VERSION"
        if not version_file.exists():
            version_file = Path(root).parent / "VERSION"
        current = tuple(map(int, version_file.read_text().strip().split(".")))
        if len(current) != 3:
            return None
        request = Request(API_URL, headers={"Accept": "application/vnd.github+json",
                                           "User-Agent": "BudDesk-UpdateCheck"})
        with urlopen(request, timeout=8) as response:
            releases = json.load(response)
        versions = []
        for release in releases:
            if release.get("draft"):
                continue
            for asset in release.get("assets", []):
                match = re.fullmatch(r"BudDesk-Setup-(\d+)\.(\d+)\.(\d+)\.exe",
                                     asset.get("name", ""))
                if match:
                    versions.append(tuple(map(int, match.groups())))
        newest = max(versions, default=current)
        return ".".join(map(str, newest)) if newest > current else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None

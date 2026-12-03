"""Firmware releases for PiPower 5 (published in this repo's GitHub releases)."""
import hashlib
import json
import os
import tempfile
import urllib.request

REPO = "sunfounder/pipower5"
API = "https://api.github.com/repos/%s/releases?per_page=50" % REPO
TAG_PREFIX = "fw-"
ASSET_PREFIX = "pipower5-firmware-iap-"


def _request(url):
    req = urllib.request.Request(url, headers={"User-Agent": "pipower5-cli"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def list_versions():
    """Return [(version, tag, assets)] for firmware releases, newest first."""
    data = json.loads(_request(API).decode())
    out = []
    for rel in data:
        tag = rel.get("tag_name", "")
        if not tag.startswith(TAG_PREFIX):
            continue
        ver = tag[len(TAG_PREFIX):]
        body = rel.get("body") or ""
        import re as _re
        m = _re.search(r"Built:\s*(\d{4}-\d{2}-\d{2})", body)
        date = m.group(1) if m else (rel.get("published_at") or rel.get("created_at") or "")[:10]
        out.append((ver, tag, rel.get("assets", []), date))
    return out


def latest_version():
    versions = list_versions()
    if not versions:
        raise RuntimeError("no firmware release (%s*) found in %s" % (TAG_PREFIX, REPO))
    return versions[0][0]


def _pick_asset(assets):
    for a in assets:
        name = a.get("name", "")
        if name.startswith(ASSET_PREFIX) and name.endswith(".bin"):
            return a
    return None


def download(version=None, dest_dir=None, progress=None):
    """Download a firmware bin; returns (path, version). Verifies sha256."""
    versions = list_versions()
    if not versions:
        raise RuntimeError("no firmware release (%s*) found in %s" % (TAG_PREFIX, REPO))
    if version:
        match = [v for v in versions if v[0] == version]
        if not match:
            raise RuntimeError("firmware %s not found; available: %s"
                               % (version, ", ".join(v[0] for v in versions)))
        ver, tag, assets, _date = match[0]
    else:
        ver, tag, assets, _date = versions[0]

    asset = _pick_asset(assets)
    if asset is None:
        raise RuntimeError("release %s has no %s*.bin asset" % (tag, ASSET_PREFIX))

    dest_dir = dest_dir or tempfile.mkdtemp(prefix="pipower5-fw-")
    path = os.path.join(dest_dir, asset["name"])
    total = int(asset.get("size") or 0)
    req = urllib.request.Request(asset["browser_download_url"],
                                 headers={"User-Agent": "pipower5-cli"})
    blob = bytearray()
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
        while True:
            chunk = r.read(8192)
            if not chunk:
                break
            f.write(chunk)
            blob.extend(chunk)
            if progress:
                progress(len(blob), total)
    blob = bytes(blob)
    if total == 0:
        total = len(blob)

    # GitHub exposes a digest for newer releases; fall back to a .sha256 asset.
    digest = asset.get("digest") or ""
    if digest.startswith("sha256:"):
        expected = digest.split(":", 1)[1]
        actual = hashlib.sha256(blob).hexdigest()
        if actual != expected:
            raise RuntimeError("sha256 mismatch: %s != %s" % (actual, expected))
    else:
        for a in assets:
            if a.get("name", "").endswith(".sha256"):
                text = _request(a["browser_download_url"]).decode().strip()
                expected = text.split()[0]
                actual = hashlib.sha256(blob).hexdigest()
                if actual != expected:
                    raise RuntimeError("sha256 mismatch: %s != %s" % (actual, expected))
                break

    return path, ver

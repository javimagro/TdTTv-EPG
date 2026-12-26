#!/usr/bin/env python3
"""Stage fresh country bundles, carrying forward intact last-known-good data."""
import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from publish_compact_epg import DEFAULT_CONFIG

IPTV = "https://iptv-epg.org/files/epg-{}.xml.gz"
SHARE = "https://epgshare01.online/epgshare01/epg_ripper_{}1.xml.gz"
SOURCES = {
    "es": (IPTV.format("es"), SHARE.format("ES")),
    "pt": (IPTV.format("pt"), SHARE.format("PT")),
    "de": (SHARE.format("DE"), IPTV.format("de")),
    "fr": (SHARE.format("FR"), IPTV.format("fr")),
    "it": (SHARE.format("IT"), IPTV.format("it")),
    "uk": (IPTV.format("uk"), SHARE.format("UK")),
}
FILES = ("epg.bin.gz", "guide.xml.gz", "fanart.bin.gz", "version.json")


def validate_bundle(directory, country, channels):
    """Check all four artifacts before copying a complete bundle."""
    if not directory.is_dir() or any(
        not (directory / name).is_file() or (directory / name).is_symlink()
        for name in FILES
    ):
        raise RuntimeError(f"{country}: incomplete four-file bundle")
    marker = json.loads((directory / "version.json").read_text(encoding="utf-8"))
    if marker.get("country") != country:
        raise RuntimeError(f"{country}: manifest country mismatch")
    generated = datetime.fromisoformat(marker["generatedAt"])
    if generated.tzinfo is None:
        raise RuntimeError(f"{country}: unqualified manifest generation time")
    for filename, hash_key, size_key in (
        ("epg.bin.gz", "version", "compressedBytes"),
        ("fanart.bin.gz", "fanartVersion", "fanartCompressedBytes"),
    ):
        data = (directory / filename).read_bytes()
        if (len(data) != marker.get(size_key)
                or hashlib.sha256(data).hexdigest() != marker.get(hash_key)):
            raise RuntimeError(f"{country}: {filename} manifest mismatch")
        # Also validate the gzip trailer, not just its hash.
        plain = gzip.decompress(data)
        if filename == "epg.bin.gz" and len(plain) != marker.get("uncompressedBytes"):
            raise RuntimeError(f"{country}: guide binary size mismatch")
    with gzip.open(directory / "guide.xml.gz", "rb") as stream:
        root = ET.parse(stream).getroot()
    expected = {channel["epgId"] for channel in channels}
    if root.tag != "tv" or {c.get("id") for c in root.findall("channel")} != expected:
        raise RuntimeError(f"{country}: guide channel set mismatch")
    if {p.get("channel") for p in root.findall("programme")} != expected:
        raise RuntimeError(f"{country}: guide programmes missing or unexpected")
    return marker


def download_and_build(country, url, attempt, config):
    """Keep downloads and partially written publisher output isolated."""
    source = attempt / "source.xml.gz"
    print(f"{country}: downloading {url}", flush=True)
    subprocess.run([
        "curl", "--fail", "--location", "--silent", "--show-error",
        "--proto", "=https", "--proto-redir", "=https",
        "--retry", "2", "--retry-delay", "1", "--retry-max-time", "75",
        "--connect-timeout", "15", "--max-time", "60", "--max-filesize", "100000000",
        "--write-out", "HTTP %{http_code} (%{size_download} bytes)\n",
        "--output", str(source), url,
    ], check=True, timeout=100)
    subprocess.run([
        sys.executable, str(Path(__file__).with_name("publish_compact_epg.py")),
        "--country", country, "--require-current", "--config", str(config),
        "--input", str(source), "--output-dir", str(attempt / "built"),
    ], check=True, timeout=120)
    return attempt / "built" / "epg" / country


def stage_bundles(previous, output, config=DEFAULT_CONFIG, builder=download_and_build):
    """Only make output visible once every configured country is complete."""
    previous, output, config = map(lambda path: Path(path).resolve(), (previous, output, config))
    countries = json.loads(config.read_text(encoding="utf-8"))
    if set(countries) != set(SOURCES):
        raise RuntimeError("Country configuration and source map differ")
    if output.exists():
        raise RuntimeError(f"Refusing to overwrite existing stage {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    results = {}
    with tempfile.TemporaryDirectory(prefix="epg-stage-", dir=output.parent) as tmp:
        tmp = Path(tmp)
        stage = tmp / "ready"
        (stage / "epg").mkdir(parents=True)
        for country, urls in SOURCES.items():
            selected = None
            for index, url in enumerate(urls):
                try:
                    attempt = tmp / f"{country}-{index}"
                    attempt.mkdir()
                    candidate = builder(country, url, attempt, config)
                    marker = validate_bundle(candidate, country, countries[country])
                    selected = candidate
                    results[country] = ("updated", marker["generatedAt"])
                    break
                except (OSError, ValueError, KeyError, TypeError, RuntimeError,
                        ET.ParseError, EOFError, zlib.error, subprocess.SubprocessError) as error:
                    print(f"::warning::{country} source {url} failed: {error}", flush=True)
            if selected is None:
                selected = previous / "epg" / country
                marker = validate_bundle(selected, country, countries[country])
                results[country] = ("retained", marker["generatedAt"])
                print(f"::warning::{country} retained previous bundle {marker['generatedAt']}", flush=True)
            destination = stage / "epg" / country
            destination.mkdir()
            for name in FILES:
                shutil.copyfile(selected / name, destination / name)
            validate_bundle(destination, country, countries[country])
        if not any(status == "updated" for status, _ in results.values()):
            raise RuntimeError("All sources failed; retaining the published branch unchanged")
        stage.rename(output)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    results = stage_bundles(args.previous, args.output, args.config)
    lines = ["| Country | Result | Generated at |", "| --- | --- | --- |"]
    for country, (status, generated_at) in results.items():
        lines.append(f"| {country} | {status} | {generated_at} |")
    report = "\n".join(lines) + "\n"
    print(report, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(report)


if __name__ == "__main__":
    main()

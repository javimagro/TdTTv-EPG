#!/usr/bin/env python3
"""Offline regression fixtures for safe staged publishing."""
import gzip
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from publish_country_bundles import DEFAULT_CONFIG, FILES, SOURCES, stage_bundles

PUBLISHER = Path(__file__).with_name("publish_compact_epg.py")
CONFIG = json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))


def fixture(country, output, config=DEFAULT_CONFIG, *, missing=False, expired=False, title="Fresh"):
    output = Path(output)
    root = ET.Element("tv")
    now = datetime.now(timezone.utc)
    channels = CONFIG[country][1:] if missing else CONFIG[country]
    start = now - timedelta(hours=2) if expired else now - timedelta(hours=1)
    stop = now - timedelta(hours=1) if expired else now + timedelta(hours=2)
    for channel in channels:
        ident = channel["epgId"]
        ET.SubElement(root, "channel", id=ident)
        program = ET.SubElement(root, "programme", channel=ident,
                                start=start.strftime("%Y%m%d%H%M%S %z"),
                                stop=stop.strftime("%Y%m%d%H%M%S %z"))
        ET.SubElement(program, "title").text = title
    source = output / f"{country}.xml.gz"
    output.mkdir(parents=True, exist_ok=True)
    with gzip.open(source, "wb") as stream:
        ET.ElementTree(root).write(stream, encoding="utf-8")
    subprocess.run([sys.executable, str(PUBLISHER), "--country", country,
                    "--input", str(source), "--config", str(config),
                    "--output-dir", str(output), "--require-current"],
                   check=True, capture_output=True)
    return output / "epg" / country


class CountryPublicationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed = tempfile.TemporaryDirectory()
        cls.old = Path(cls.seed.name)
        for country in SOURCES:
            fixture(country, cls.old, title="Previous")

    @classmethod
    def tearDownClass(cls):
        cls.seed.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.previous = self.root / "previous"
        shutil.copytree(self.old / "epg", self.previous / "epg")
        self.output = self.root / "publish"

    def all_present(self):
        self.assertEqual(set(SOURCES), {p.name for p in (self.output / "epg").iterdir()})
        for country in SOURCES:
            self.assertEqual(set(FILES), {p.name for p in (self.output / "epg" / country).iterdir()})

    def assert_retained(self, country):
        for name in FILES:
            self.assertEqual((self.previous / "epg" / country / name).read_bytes(),
                             (self.output / "epg" / country / name).read_bytes())

    def test_uk_404_and_invalid_fallback_retains_old_but_updates_other_countries(self):
        calls = []
        def build(country, url, attempt, config):
            calls.append((country, url))
            if country == "uk":
                if url == SOURCES[country][0]:
                    partial = attempt / "built" / "epg" / country
                    partial.mkdir(parents=True)
                    (partial / "version.json").write_text("{}")
                    raise subprocess.CalledProcessError(22, ["curl"])
                return fixture(country, attempt, config, missing=True)
            return fixture(country, attempt, config)

        result = stage_bundles(self.previous, self.output, builder=build)
        self.all_present()
        self.assert_retained("uk")
        self.assertEqual("retained", result["uk"][0])
        self.assertEqual("updated", result["es"][0])
        self.assertNotEqual((self.previous / "epg/es/guide.xml.gz").read_bytes(),
                            (self.output / "epg/es/guide.xml.gz").read_bytes())
        self.assertEqual(list(SOURCES["uk"]), [url for country, url in calls if country == "uk"])
        self.assertIn("epg-uk.xml.gz", SOURCES["uk"][0])

    def test_same_country_fallback_current_and_complete_is_published(self):
        def build(country, url, attempt, config):
            if country == "es" and url == SOURCES[country][0]:
                return fixture(country, attempt, config, expired=True)
            return fixture(country, attempt, config)
        result = stage_bundles(self.previous, self.output, builder=build)
        self.all_present()
        self.assertTrue(all(status == "updated" for status, _ in result.values()))

    def test_no_previous_bundle_aborts_promotion(self):
        (self.previous / "epg/de/version.json").unlink()
        def build(country, url, attempt, config):
            if country == "de":
                raise subprocess.CalledProcessError(22, ["curl"])
            return fixture(country, attempt, config)
        with self.assertRaisesRegex(RuntimeError, "incomplete four-file"):
            stage_bundles(self.previous, self.output, builder=build)
        self.assertFalse(self.output.exists())

    def test_corrupt_previous_manifest_hash_aborts_promotion(self):
        (self.previous / "epg/uk/fanart.bin.gz").write_bytes(b"corrupt")
        def build(country, url, attempt, config):
            if country == "uk":
                raise subprocess.CalledProcessError(22, ["curl"])
            return fixture(country, attempt, config)
        with self.assertRaisesRegex(RuntimeError, "manifest mismatch"):
            stage_bundles(self.previous, self.output, builder=build)
        self.assertFalse(self.output.exists())

    def test_all_sources_fail_no_new_branch(self):
        def build(country, url, attempt, config):
            raise subprocess.CalledProcessError(22, ["curl"])
        with self.assertRaisesRegex(RuntimeError, "All sources failed"):
            stage_bundles(self.previous, self.output, builder=build)
        self.assertFalse(self.output.exists())

    def test_partial_new_bundle_does_not_replace_valid_previous(self):
        def build(country, url, attempt, config):
            candidate = fixture(country, attempt, config)
            if country == "fr":
                (candidate / "guide.xml.gz").unlink()
            return candidate
        result = stage_bundles(self.previous, self.output, builder=build)
        self.all_present()
        self.assertEqual("retained", result["fr"][0])
        self.assert_retained("fr")


if __name__ == "__main__":
    unittest.main()

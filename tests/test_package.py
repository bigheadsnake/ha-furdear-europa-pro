"""Lightweight offline checks for the release tree."""

import ast
import json
from pathlib import Path
import re
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "furdear_europa"
COMPONENT = ROOT / "custom_components" / DOMAIN


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def leaves(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from leaves(value, (*path, key))
    else:
        yield path


class PackageTests(unittest.TestCase):
    def test_metadata(self):
        manifest = read_json(COMPONENT / "manifest.json")
        self.assertEqual(manifest["domain"], DOMAIN)
        self.assertTrue(manifest["config_flow"])
        self.assertEqual(manifest["requirements"], [
            "tinytuya==1.21.1", "tuya-device-sharing-sdk==0.2.15",
        ])
        self.assertNotIn("tuya", manifest["dependencies"])
        for module in COMPONENT.glob("*.py"):
            source = module.read_text(encoding="utf-8")
            self.assertNotIn("homeassistant.components.tuya", source)
            self.assertNotRegex(source, r"""async_(?:loaded_)?entries\(["']tuya""")
        self.assertEqual(read_json(ROOT / "hacs.json")["name"], manifest["name"])
        for key in ("codeowners", "documentation", "issue_tracker", "version"):
            self.assertTrue(manifest[key])
        self.assertIn("MIT License", (ROOT / "LICENSE").read_text(encoding="utf-8"))
        for path in COMPONENT.glob("*.py"):
            ast.parse(path.read_text(encoding="utf-8"))

    def test_translations(self):
        en = read_json(COMPONENT / "translations/en.json")
        zh = read_json(COMPONENT / "translations/zh-Hans.json")
        self.assertEqual(en, read_json(COMPONENT / "strings.json"))
        self.assertEqual(set(leaves(en)), set(leaves(zh)))
        self.assertEqual(sum(map(len, en["entity"].values())), 25)

    def test_brand(self):
        for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
            image = (COMPONENT / "brand" / name).read_bytes()
            self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", image[16:24]), (size, size))
            self.assertEqual(image[25], 6)  # RGBA

    def test_public_docs(self):
        source = (COMPONENT / "discovery.py").read_text(encoding="utf-8")
        product = re.search(r'PRODUCT_ID = "(.+?)"', source).group(1)
        for path in [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(product, text)
            self.assertNotRegex(text, r"\b(?:192\.168\.|10\.\d+\.)\d+\.\d+\b")
            for link in re.findall(r"\]\(([^)#]+)\)", text):
                if "://" not in link:
                    self.assertTrue((path.parent / link).exists(), link)

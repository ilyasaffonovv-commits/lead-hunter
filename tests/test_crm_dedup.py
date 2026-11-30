"""Dedup-key regressions. Run: python -m unittest tests.test_crm_dedup  (from the project root)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autobot.crm import CRM, _domain, dedup_keys_for  # noqa: E402


class DomainTests(unittest.TestCase):
    def test_www_prefix_only(self):
        self.assertEqual(_domain("https://www.example.kz/path"), "example.kz")
        self.assertEqual(_domain("http://www2.example.kz"), "example.kz")

    def test_hosts_starting_with_w_are_not_mangled(self):
        # old code: "web-studio.kz".lstrip("www.") -> "eb-studio.kz"
        self.assertEqual(_domain("https://web-studio.kz/"), "web-studio.kz")
        self.assertEqual(_domain("https://wood.kz"), "wood.kz")
        self.assertEqual(_domain("https://wwwtrade.kz"), "wwwtrade.kz")

    def test_port_and_credentials_dropped(self):
        self.assertEqual(_domain("https://user:pw@www.site.kz:8080/x?y=1"), "site.kz")

    def test_empty(self):
        self.assertEqual(_domain(""), "")
        self.assertEqual(_domain("no scheme"), "")


class DedupTests(unittest.TestCase):
    def test_same_site_with_and_without_www_collide(self):
        a = dedup_keys_for(company_name="A", website="https://www.wood.kz")
        b = dedup_keys_for(company_name="B", website="https://wood.kz/about")
        self.assertTrue({k for k in a if k.startswith("site:")} & b)

    def test_legacy_mangled_stored_key_still_matches_fixed_key(self):
        crm = CRM(path=Path("nonexistent.csv"), history=Path("nonexistent.jsonl"))
        crm.rows.append({
            "company_name": "Wood", "website": "https://wood.kz", "whatsapp": "", "email": "",
            "source_urls": "", "status": "CONTACTED",
            "dedup_keys": "name:wood | site:ood.kz",  # what the buggy _domain used to store
        })
        self.assertIsNotNone(crm.find_duplicate(dedup_keys_for(company_name="Other", website="https://wood.kz")))


if __name__ == "__main__":
    unittest.main()

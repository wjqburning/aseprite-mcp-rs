"""Failure cases for the generated documentation, using a disposable Pages tree."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import build
import check


class TextIndexes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "project"
        shutil.copytree(build.OUT, self.out)
        context = patch.object(check, "OUT", self.out)
        context.start()
        self.addCleanup(context.stop)

    def test_missing_translation(self):
        (self.out / "zh/comparison/index.html").unlink()
        with self.assertRaises(FileNotFoundError):
            check.check_pages()

    def test_stale_downloads(self):
        for name in ("llms.txt", "llms-full.txt"):
            with self.subTest(name=name):
                path = self.out / name
                text = path.read_text()
                path.write_text(text + text)
                with self.assertRaisesRegex(AssertionError, name):
                    check.check_pages()
                path.write_text(text)

    def test_invalid_targets(self):
        locations = [build.ORIGIN + build.BASE]
        for target in ("../headless/", "/headless/", "unknown/", "assets/absent.png",
                       "#unknown", "%2e%2e/other.txt"):
            link = build.ORIGIN + build.BASE + target
            with self.subTest(link=link), self.assertRaises(AssertionError):
                check.check_url(link, locations)

    def test_duplicate_body_under_new_title(self):
        en = build.article("en", "animation")
        zh = ("另一标题", "另一摘要", "\n" + en[2])
        with self.assertRaisesRegex(ValueError, "duplicate guide"):
            build.indexes({"en": {"animation": en}, "zh": {"animation": zh}})

    def test_example_is_literal_and_links_use_page_base(self):
        text = "[Next](../skills/)\n\n```md\n[Sample](../unchanged/)\n```"
        guides = {lang: {"codex": (lang, lang, text + "\n\n" + lang)} for lang in build.LANGUAGES}
        full = build.indexes(guides)["llms-full.txt"]
        for lang in build.LANGUAGES:
            self.assertIn(f"[Next]({build.ORIGIN}{build.url(lang, 'skills')})", full)
        self.assertEqual(full.count("[Sample](../unchanged/)"), 2)


if __name__ == "__main__":
    unittest.main()

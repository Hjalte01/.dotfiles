"""Regressions for Vortex's full chapter list, independent of its visible links.

Run against the patched source with PYTHONPATH=manga python3 -B test_vortex.py.
Fixtures use the public site's hydration syntax; no remote requests are needed.
"""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from server import Library
from sources import SourceError, reader_catalog, vortex_chapters


SERIES = "https://vortexscans.org/series/the-god-of-high-school"


def chapter_record(chapter, *, title="", locked=False, slug=None, index=80):
    slug = slug or f"chapter-{chapter}"
    return (
        f'$R[{index}]={{id:{index},slug:{json.dumps(slug)},number:{chapter},'
        f'title:{json.dumps(title)},isLocked:{"!0" if locked else "!1"},'
        'isPermanentlyLocked:!1,isShortLinkLocked:!1}'
    )


def document(records, *, total=None):
    count = len(records) if total is None else total
    # Start Reading and the newest chapters are the only rendered anchors.
    anchors = "".join(
        f'<a href="{SERIES}/chapter-{chapter}">{chapter}</a>'
        for chapter in [1, *range(570, 545, -1)]
    )
    return (
        f"<h1>The God of High School</h1>{anchors}<script>"
        f"initialChapters:$R[79]=[{','.join(records)}],totalChapterCount:{count}"
        "</script>"
    )


class VortexTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.library = Library(Path(state.name))

    def save(self, read="26"):
        self.library.save({"mode": "auto", "url": SERIES, "read": read,
                           "status": "reading", "priority": 0})
        return self.library.export()["series"][0]

    def refresh(self, original, html):
        with patch("sources.fetch", return_value=html):
            self.library.refresh(original)
        return self.library.summaries()[0]

    def test_full_list_repairs_the_jump_from_chapter_one_to_recent_chapters(self):
        original = self.save()
        records = [chapter_record(str(chapter), index=80 + chapter)
                   for chapter in range(570, 0, -1)]
        view = self.refresh(original, document(records))
        self.assertEqual((view["read"], view["latest"], view["chapterCount"]),
                         ("26", "570", 570))
        self.assertEqual(view["next"][:2], ["27", SERIES + "/chapter-27"])
        self.assertEqual(view["unread"], 544)
        self.assertFalse(view["partial"])
        self.assertEqual(view["error"], "")
        saved = self.library.export()["series"][0]
        self.assertEqual({row[0] for row in saved["chapters"]},
                         {str(chapter) for chapter in range(1, 571)})

    def test_refresh_keeps_progress_saved_while_the_source_is_loading(self):
        original = self.save()
        html = document([chapter_record("27"), chapter_record("28"), chapter_record("29")])

        def loaded(*args, **kwargs):
            self.library.progress(original["id"], "28")
            return html

        with patch("sources.fetch", side_effect=loaded):
            self.library.refresh(original)
        view = self.library.summaries()[0]
        self.assertEqual((view["read"], view["next"][0]), ("28", "29"))

    def test_decimal_chapters_and_locked_rows_keep_their_source_metadata(self):
        original = self.save()
        records = [chapter_record("27", title="Locked bonus", locked=True),
                   chapter_record("26.5", title="Extra"), chapter_record("26")]
        view = self.refresh(original, document(records))
        self.assertEqual(view["next"], ["26.5", SERIES + "/chapter-26.5", "Extra"])
        self.assertEqual((view["unread"], view["lockedUnread"]), (1, 1))
        self.assertFalse(self.library.advance(original["id"],
                         {"read": "27", "url": SERIES + "/chapter-27"})["changed"])

    def test_shortlink_and_permanent_locks_also_prevent_automatic_progress(self):
        original = self.save()
        records = [chapter_record("27").replace("isShortLinkLocked:!1", "isShortLinkLocked:!0"),
                   chapter_record("28").replace("isPermanentlyLocked:!1", "isPermanentlyLocked:!0"),
                   chapter_record("29")]
        view = self.refresh(original, document(records))
        self.assertEqual((view["next"][0], view["unread"], view["lockedUnread"]), ("29", 1, 2))
        for chapter in ("27", "28"):
            self.assertFalse(self.library.advance(original["id"],
                             {"read": chapter, "url": SERIES + "/chapter-" + chapter})["changed"])

    def test_escaped_title_text_cannot_supply_structure_or_change_boolean_tokens(self):
        title = 'A ],totalChapterCount:1 {braces},number:999,!0,$R[42]= "quote" \\x3C'
        record = chapter_record("26.5", title=title)
        # Vortex's serializer escapes HTML-sensitive text with JS hex escapes.
        record = record.replace('title:"A ', 'title:"\\x3CExtra\\x3E A ')
        chapters, locked, published = vortex_chapters(document([record]), SERIES)
        self.assertEqual(chapters["26.5"][2], "<Extra> " + title)
        self.assertEqual(locked, set())
        self.assertEqual(published, "")
        self.assertEqual(list(chapters), ["26.5"])

    def test_newest_chapter_creation_date_survives_refresh(self):
        records = [chapter_record("26"), chapter_record("27").replace(
            'title:""', 'title:"",createdAt:"2025-11-03T11:00:00Z",updatedAt:"2025-11-07T04:22:00Z"')]
        view = self.refresh(self.save(), document(records))
        self.assertEqual(view["lastRelease"], "2025-11-03T11:00:00+00:00")

    def test_incomplete_or_unusable_hydration_is_rejected(self):
        good = chapter_record("27")
        examples = {
            "missing total": f"initialChapters:$R[79]=[{good}]",
            "wrong total": document([good], total=570),
            "zero total": document([], total=0),
            "excessive total": document([good], total=10001),
            "unclosed array": f"initialChapters:$R[79]=[{good}",
            "unsupported reference": document(["$R[80]"]),
            "executable expression": document(["(()=>({}))()"]),
        }
        for name, html in examples.items():
            with self.subTest(name=name), self.assertRaises(SourceError):
                vortex_chapters(html, SERIES)

    def test_invalid_chapter_identity_and_lock_metadata_are_rejected(self):
        examples = {
            "duplicate chapter": [chapter_record("27"), chapter_record("27")],
            "slug mismatch": [chapter_record("27", slug="chapter-28")],
            "other series": [chapter_record("27", slug="../another-title/chapter-27")],
            "missing lock": [chapter_record("27").replace(",isLocked:!1", "")],
            "non boolean lock": [chapter_record("27").replace("isLocked:!1", 'isLocked:"false"')],
            "non boolean shortlink lock": [chapter_record("27").replace(
                "isShortLinkLocked:!1", "isShortLinkLocked:null")],
            "duplicate lock field": [chapter_record("27").replace(
                "isLocked:!1", "isLocked:!0,isLocked:!1")],
            "invalid title": [chapter_record("27").replace('title:""', "title:[]")],
        }
        for name, records in examples.items():
            with self.subTest(name=name), self.assertRaises(SourceError):
                vortex_chapters(document(records), SERIES)

    def test_failed_refresh_preserves_the_previous_complete_catalog_and_progress(self):
        original = self.save()
        view = self.refresh(original, document([chapter_record("26"), chapter_record("27")]))
        self.assertEqual(view["next"][0], "27")
        before = self.library.export()["series"][0]
        view = self.refresh(before, document([chapter_record("570")], total=570))
        self.assertEqual(view["read"], "26")
        self.assertEqual(view["next"][0], "27")
        self.assertEqual(view["chapterCount"], 2)
        self.assertIn("complete chapter list", view["error"])
        self.assertEqual(self.library.export()["series"][0]["chapters"], before["chapters"])

    def test_old_html_without_hydration_keeps_the_existing_partial_catalog_fallback(self):
        original = self.save()
        original["chapters"] = [["26", SERIES + "/chapter-26", "Saved"]]
        html = (f'<a href="{SERIES}/chapter-570">570</a>'
                '<script>totalChapterCount:570</script>')
        with patch("sources.fetch", return_value=html):
            catalog = reader_catalog(original)
        self.assertTrue(catalog.partial)
        self.assertEqual({row[0] for row in catalog.chapters}, {"26", "570"})


if __name__ == "__main__":
    unittest.main()

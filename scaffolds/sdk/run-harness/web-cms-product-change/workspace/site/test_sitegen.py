import json  # noqa: D100  # TODO(AE-386)
import tempfile
import unittest
from pathlib import Path

import sitegen

CONTENT = Path(__file__).parent / "content" / "events.json"


# docstr-coverage:excused `TODO(AE-386): document SitegenTest.`
class SitegenTest(unittest.TestCase):
    # docstr-coverage:excused `TODO(AE-386): document test_listing_is_newest_first.`
    def test_listing_is_newest_first(self):  # type: ignore[no-untyped-def]  # TODO(AE-387)
        dates = [event["date"] for event in sitegen.load_events(CONTENT)]
        self.assertEqual(dates, sorted(dates, reverse=True))

    # docstr-coverage:excused `TODO(AE-386): document test_every_event_page_shows_title_date_and_summary.`
    def test_every_event_page_shows_title_date_and_summary(self):  # type: ignore[no-untyped-def]  # TODO(AE-387)
        with tempfile.TemporaryDirectory() as out:
            for event in sitegen.build(CONTENT, out):
                page = (Path(out) / f"{event['slug']}.html").read_text()
                for field in ("title", "date", "summary"):
                    self.assertIn(event[field], page)

    # docstr-coverage:excused `TODO(AE-386): document test_listing_links_every_event.`
    def test_listing_links_every_event(self):  # type: ignore[no-untyped-def]  # TODO(AE-387)
        events = sitegen.load_events(CONTENT)
        index = sitegen.render_index(events)
        for event in events:
            self.assertIn(f'href="{event["slug"]}.html"', index)

    # docstr-coverage:excused `TODO(AE-386): document test_missing_required_field_is_rejected.`
    def test_missing_required_field_is_rejected(self):  # type: ignore[no-untyped-def]  # TODO(AE-387)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.json"
            path.write_text(json.dumps([{"slug": "x", "title": "X", "date": "2026-01-01"}]))
            with self.assertRaisesRegex(ValueError, "missing summary"):
                sitegen.load_events(path)


if __name__ == "__main__":
    unittest.main()

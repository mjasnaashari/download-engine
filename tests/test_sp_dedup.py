import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from spotify.sp_dedup import filter_missing_entries, normalize_track_key, scan_local_library


class TestNormalizeTrackKey(unittest.TestCase):
    def test_artist_title_and_title_artist_match_with_noise_and_punctuation(self):
        local_keys = normalize_track_key("505 (2011 Remastered) - Arctic Monkeys.mp3")
        query_keys = normalize_track_key("Arctic Monkeys - 505")
        self.assertTrue(local_keys & query_keys)

    def test_underscore_maps_to_question_mark_and_strips_quotes_brackets(self):
        local_keys = normalize_track_key("What's Going On_ [Live] - Marvin Gaye.flac")
        query_keys = normalize_track_key("Marvin Gaye - What's Going On?")
        self.assertEqual(local_keys, query_keys)

    def test_strips_any_19xx_20xx_year_in_multi_word_tags_but_keeps_single_word_year_titles(self):
        self.assertEqual(
            normalize_track_key("David Bowie - Space Oddity (1997 Remix).mp3"),
            normalize_track_key("Space Oddity - David Bowie"),
        )
        self.assertEqual(normalize_track_key("1999.mp3"), {"1999"})
        self.assertEqual(
            normalize_track_key("Prince - 1999 (2019 Remaster).mp3"),
            normalize_track_key("1999 - Prince"),
        )
        self.assertFalse(
            normalize_track_key("Prince - 1999") & normalize_track_key("Prince - 1985")
        )


class TestLibraryDeduplication(unittest.TestCase):
    def test_scan_local_library_finds_nested_audio_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub = os.path.join(tmp, "Arctic Monkeys")
            os.makedirs(sub)
            open(os.path.join(sub, "505 - Arctic Monkeys.mp3"), "w").close()
            open(os.path.join(tmp, "cover.jpg"), "w").close()
            open(os.path.join(tmp, "notes.txt"), "w").close()

            items = scan_local_library(tmp)
            self.assertEqual(len(items), 1)
            self.assertIn("505 - arctic monkeys", items[0]["keys"])

    def test_filter_missing_entries_splits_owned_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "505 (2011 Remaster) - Arctic Monkeys.mp3"), "w").close()
            open(os.path.join(tmp, "Sting - Shape Of My Heart.flac"), "w").close()

            entries = [
                "Arctic Monkeys - 505",
                "Shape Of My Heart - Sting",
                "Radiohead - Creep",
            ]
            buf = io.StringIO()
            with redirect_stdout(buf):
                missing, owned = filter_missing_entries(entries, tmp)

            self.assertEqual(missing, ["Radiohead - Creep"])
            self.assertEqual(owned, ["Arctic Monkeys - 505", "Shape Of My Heart - Sting"])
            self.assertIn("2", buf.getvalue())

    def test_scan_local_library_raises_for_missing_directory(self):
        with self.assertRaises(FileNotFoundError):
            scan_local_library("/nonexistent/music/library/path")


if __name__ == "__main__":
    unittest.main()

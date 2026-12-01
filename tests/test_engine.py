import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import engine


class TestEngineRouting(unittest.TestCase):
    def test_routes_spotify_url_and_plain_text_to_sp_download(self):
        for target in (
            "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
            "spotify:track:6rqhFgbbKwnb9MLmUQDhG6",
            "Sting - Shape Of My Heart",
        ):
            with self.subTest(target=target):
                with patch("engine.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
                    rc = engine.main(["-u", target, "-o", "./music", "--dry-run"])
                self.assertEqual(rc, 0)
                cmd = mock_run.call_args[0][0]
                self.assertEqual(cmd[0], sys.executable)
                self.assertTrue(cmd[1].endswith("spotify/sp_download.py"))
                self.assertIn("--dry-run", cmd)
                self.assertIn("./music", cmd)

    def test_routes_youtube_single_vs_playlist_correctly(self):
        cases = [
            (["-u", "https://youtu.be/dQw4w9WgXcQ", "-q", "1080p", "--browser", "brave"], "youtube/yt_download.py"),
            (["-u", "https://www.youtube.com/watch?v=abc&list=PL123"], "youtube/yt_download.py"),
            (["-u", "https://www.youtube.com/watch?v=abc&list=PL123", "--playlist"], "youtube/yt_playlist.py"),
            (["-u", "https://www.youtube.com/playlist?list=PL123", "-q", "720p"], "youtube/yt_playlist.py"),
            (["-u", "https://www.youtube.com/playlist?list=PL123", "--list"], "youtube/yt_list.py"),
        ]
        for argv, expected_script in cases:
            with self.subTest(argv=argv):
                with patch("engine.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
                    rc = engine.main(argv)
                self.assertEqual(rc, 0)
                cmd = mock_run.call_args[0][0]
                self.assertEqual(cmd[0], sys.executable)
                self.assertTrue(cmd[1].endswith(expected_script), f"got {cmd[1]} for {argv}")

    def test_routes_input_file_first_valid_line_for_spotify_and_youtube_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            sp_file = os.path.join(tmp, "sp.txt")
            with open(sp_file, "w", encoding="utf-8") as f:
                f.write("# comment\n\nArctic Monkeys - 505\n")

            with patch("engine.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
                rc = engine.main(["-i", sp_file, "--check-dir", tmp])
            self.assertEqual(rc, 0)
            self.assertTrue(mock_run.call_args[0][0][1].endswith("spotify/sp_download.py"))
            self.assertIn("-i", mock_run.call_args[0][0])

            yt_file = os.path.join(tmp, "yt.txt")
            with open(yt_file, "w", encoding="utf-8") as f:
                f.write("# comment\nhttps://youtu.be/abc\nhttps://www.youtube.com/playlist?list=PL1\n")

            with patch("engine.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
                rc = engine.main(["-i", yt_file, "-q", "720p"])
            self.assertEqual(rc, 0)
            self.assertEqual(mock_run.call_count, 2)
            self.assertTrue(mock_run.call_args_list[0][0][0][1].endswith("youtube/yt_download.py"))
            self.assertTrue(mock_run.call_args_list[1][0][0][1].endswith("youtube/yt_playlist.py"))

    def test_mixed_input_file_and_combined_url_dispatch_without_dropping_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            mixed = os.path.join(tmp, "mixed.txt")
            with open(mixed, "w", encoding="utf-8") as f:
                f.write("https://youtu.be/abc\nhttps://open.spotify.com/track/123\n")

            with patch("engine.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
                rc = engine.main(["-u", "https://youtu.be/first", "-i", mixed])

            self.assertEqual(rc, 0)
            self.assertEqual(mock_run.call_count, 3)
            self.assertTrue(mock_run.call_args_list[0][0][0][1].endswith("youtube/yt_download.py"))
            self.assertTrue(mock_run.call_args_list[1][0][0][1].endswith("youtube/yt_download.py"))
            self.assertTrue(mock_run.call_args_list[2][0][0][1].endswith("spotify/sp_download.py"))
            self.assertNotIn("-i", mock_run.call_args_list[2][0][0])

    def test_forwards_lrc_only_when_requested(self):
        with patch("engine.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
            engine.main(["-u", "Sting - Shape Of My Heart"])
        self.assertNotIn("--lrc", mock_run.call_args[0][0])

        with patch("engine.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
            engine.main(["-u", "Sting - Shape Of My Heart", "--lrc"])
        self.assertIn("--lrc", mock_run.call_args[0][0])


if __name__ == "__main__":
    unittest.main()

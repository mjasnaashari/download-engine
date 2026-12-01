import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from spotify import sp_download


class TestResolveSpotdlBin(unittest.TestCase):
    def test_prefers_spotdl_bin_env_var(self):
        with tempfile.NamedTemporaryFile() as fake_bin:
            os.chmod(fake_bin.name, 0o755)
            with patch.dict(os.environ, {"SPOTDL_BIN": fake_bin.name}, clear=False):
                self.assertEqual(sp_download.resolve_spotdl_bin(), fake_bin.name)

    def test_falls_back_to_venv_spotdl_then_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            venv_bin = os.path.join(tmp, ".venv-spotdl", "bin", "spotdl")
            os.makedirs(os.path.dirname(venv_bin))
            open(venv_bin, "w").close()
            os.chmod(venv_bin, 0o755)

            with patch.dict(os.environ, {"SPOTDL_BIN": ""}, clear=False):
                self.assertEqual(sp_download.resolve_spotdl_bin(repo_root=tmp), venv_bin)

    def test_exits_with_setup_hint_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"SPOTDL_BIN": ""}, clear=False):
                with patch("spotify.sp_download.shutil.which", return_value=None):
                    with self.assertRaises(SystemExit) as ctx:
                        sp_download.resolve_spotdl_bin(repo_root=tmp)
                    self.assertNotEqual(ctx.exception.code, 0)


class TestSpDownloadValidation(unittest.TestCase):
    def test_requires_url_or_input_file(self):
        with self.assertRaises(SystemExit) as ctx:
            sp_download.main([])
        self.assertNotEqual(ctx.exception.code, 0)

    def test_dry_run_reads_input_file_ignores_comments_and_skips_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = os.path.join(tmp, "spotdl")
            open(fake_bin, "w").close()
            os.chmod(fake_bin, 0o755)

            batch = os.path.join(tmp, "tracks.txt")
            with open(batch, "w", encoding="utf-8") as f:
                f.write("# comment line\n\n  Sting - Shape Of My Heart  \nhttps://open.spotify.com/track/123\n")

            cookies = os.path.join(tmp, "cookies.txt")
            open(cookies, "w").close()
            out_dir = os.path.join(tmp, "out")

            buf = io.StringIO()
            with patch.dict(os.environ, {"SPOTDL_BIN": fake_bin}, clear=False):
                with patch("spotify.sp_download.subprocess.run") as mock_run:
                    with redirect_stdout(buf):
                        rc = sp_download.main([
                            "-i", batch,
                            "-o", out_dir,
                            "-f", "flac",
                            "-b", "auto",
                            "--cookies", cookies,
                            "--threads", "2",
                            "--overwrite", "force",
                            "--dry-run",
                        ])

            self.assertEqual(rc, 0)
            mock_run.assert_not_called()
            printed = buf.getvalue()
            self.assertIn(fake_bin, printed)
            self.assertIn("Sting - Shape Of My Heart", printed)
            self.assertIn("https://open.spotify.com/track/123", printed)
            self.assertNotIn("--generate-lrc", printed)
            self.assertIn("--cookie-file", printed)

    def test_executes_spotdl_and_propagates_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = os.path.join(tmp, "spotdl")
            open(fake_bin, "w").close()
            os.chmod(fake_bin, 0o755)
            out_dir = os.path.join(tmp, "downloads")

            with patch.dict(os.environ, {"SPOTDL_BIN": fake_bin}, clear=False):
                with patch("spotify.sp_download.subprocess.run", return_value=subprocess.CompletedProcess([], 2)) as mock_run:
                    rc = sp_download.main(["-u", "Arctic Monkeys - 505", "-o", out_dir])

            self.assertEqual(rc, 2)
            self.assertTrue(os.path.isdir(out_dir))
            called_cmd = mock_run.call_args[0][0]
            self.assertEqual(
                called_cmd,
                [
                    fake_bin,
                    "download",
                    "Arctic Monkeys - 505",
                    "--format", "mp3",
                    "--bitrate", "320k",
                    "--output", os.path.join(out_dir, "{title} - {artist}.{output-ext}"),
                    "--threads", "4",
                    "--overwrite", "skip",
                ],
            )

    def test_lrc_flag_enables_generate_lrc(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = os.path.join(tmp, "spotdl")
            open(fake_bin, "w").close()
            os.chmod(fake_bin, 0o755)
            out_dir = os.path.join(tmp, "downloads")

            with patch.dict(os.environ, {"SPOTDL_BIN": fake_bin}, clear=False):
                with patch("spotify.sp_download.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as mock_run:
                    rc = sp_download.main(["-u", "Arctic Monkeys - 505", "-o", out_dir, "--lrc"])

            self.assertEqual(rc, 0)
            self.assertIn("--generate-lrc", mock_run.call_args[0][0])

    def test_check_dir_skips_owned_text_queries_and_exits_early_when_none_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = os.path.join(tmp, "spotdl")
            open(fake_bin, "w").close()
            os.chmod(fake_bin, 0o755)

            lib_dir = os.path.join(tmp, "music")
            os.makedirs(lib_dir)
            open(os.path.join(lib_dir, "505 - Arctic Monkeys.mp3"), "w").close()

            batch = os.path.join(tmp, "tracks.txt")
            with open(batch, "w", encoding="utf-8") as f:
                f.write("Arctic Monkeys - 505\n")

            with patch.dict(os.environ, {"SPOTDL_BIN": fake_bin}, clear=False):
                with patch("spotify.sp_download.subprocess.run") as mock_run:
                    rc = sp_download.main(["-i", batch, "--check-dir", lib_dir])

            self.assertEqual(rc, 0)
            mock_run.assert_not_called()

    def test_check_dir_filters_spotify_playlist_via_save_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = os.path.join(tmp, "spotdl")
            open(fake_bin, "w").close()
            os.chmod(fake_bin, 0o755)

            lib_dir = os.path.join(tmp, "music")
            os.makedirs(lib_dir)
            open(os.path.join(lib_dir, "505 (2011 Remaster) - Arctic Monkeys.mp3"), "w").close()

            seen_download_tracks = []

            def fake_run(cmd):
                if cmd[1] == "save":
                    save_path = cmd[cmd.index("--save-file") + 1]
                    with open(save_path, "w", encoding="utf-8") as f:
                        json.dump([
                            {"name": "505", "artist": "Arctic Monkeys", "artists": ["Arctic Monkeys"]},
                            {"name": "Creep", "artist": "Radiohead", "artists": ["Radiohead"]},
                        ], f)
                    return subprocess.CompletedProcess(cmd, 0)
                if cmd[1] == "download":
                    spotdl_file = cmd[2]
                    with open(spotdl_file, encoding="utf-8") as f:
                        seen_download_tracks.extend(json.load(f))
                    return subprocess.CompletedProcess(cmd, 0)
                raise AssertionError(f"Unexpected cmd: {cmd}")

            with patch.dict(os.environ, {"SPOTDL_BIN": fake_bin}, clear=False):
                with patch("spotify.sp_download.subprocess.run", side_effect=fake_run) as mock_run:
                    rc = sp_download.main([
                        "-u", "https://open.spotify.com/playlist/abc",
                        "--check-dir", lib_dir,
                        "-o", os.path.join(tmp, "out"),
                    ])

            self.assertEqual(rc, 0)
            self.assertEqual(mock_run.call_count, 2)
            self.assertEqual([t["name"] for t in seen_download_tracks], ["Creep"])


if __name__ == "__main__":
    unittest.main()

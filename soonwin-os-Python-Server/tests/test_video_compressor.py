import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.utils.video_compressor import (
    TARGET_BYTES,
    _audio_plan,
    _build_plan,
    _output_size_is_valid,
)


class VideoCompressorPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.source = Path(self.temp_dir.name) / "sample.mp4"

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_source(self, size):
        with self.source.open("wb") as stream:
            stream.truncate(size)

    def make_info(self, **overrides):
        info = {
            "duration": 60.0,
            "width": 1920,
            "height": 1080,
            "display_width": 1920,
            "display_height": 1080,
            "fps": 60.0,
            "video_bitrate": 10_000_000,
            "has_audio": True,
            "audio_codec": "aac",
            "audio_bitrate": 64_000,
        }
        info.update(overrides)
        return info

    def test_compression_under_limit_keeps_original_without_transcoding(self):
        self.write_source(TARGET_BYTES)
        plan = _build_plan(self.source, self.make_info(), compress_enabled=True)
        self.assertEqual(plan["action"], "original")
        self.assertIsNone(plan["output"])

    def test_over_limit_compression_preserves_existing_aggressive_scale_policy(self):
        self.write_source(TARGET_BYTES + 1)
        plan = _build_plan(self.source, self.make_info(), compress_enabled=True)
        self.assertEqual(plan["action"], "compress")
        self.assertEqual(plan["output_fps"], 30.0)
        self.assertEqual(plan["scale_filter"], "scale=-2:720")
        self.assertEqual(plan["audio_plan"]["mode"], "copy")
        self.assertEqual(plan["audio_plan"]["bitrate"], 64_000)
        self.assertLessEqual(plan["video_bitrate"], self.make_info()["video_bitrate"])

    def test_watermark_under_limit_still_builds_a_transcode_plan(self):
        self.write_source(TARGET_BYTES - 1)
        with patch("app.utils.video_compressor._logo_geometry", return_value={"logo_path": "logo"}):
            plan = _build_plan(
                self.source,
                self.make_info(),
                watermark_enabled=True,
                compress_enabled=False,
            )
        self.assertEqual(plan["action"], "watermark")
        self.assertEqual(plan["audio_plan"]["mode"], "copy")

    def test_audio_transcode_does_not_raise_source_bitrate(self):
        plan = _audio_plan(
            self.make_info(audio_codec="pcm_s16le", audio_bitrate=48_000),
            size_limited=False,
        )
        self.assertEqual(plan["mode"], "aac")
        self.assertEqual(plan["bitrate"], 48_000)

    def test_compatible_audio_is_copied_without_size_pressure(self):
        plan = _audio_plan(
            self.make_info(audio_codec="aac", audio_bitrate=128_000),
            size_limited=False,
        )
        self.assertEqual(plan["mode"], "copy")
        self.assertEqual(plan["bitrate"], 128_000)

    def test_target_limited_audio_can_be_reencoded_below_source_rate(self):
        plan = _audio_plan(
            self.make_info(duration=600.0, audio_bitrate=256_000),
            size_limited=True,
        )
        self.assertEqual(plan["mode"], "aac")
        self.assertLess(plan["bitrate"], 256_000)

    def test_silent_video_stays_silent(self):
        plan = _audio_plan(self.make_info(has_audio=False), size_limited=True)
        self.assertEqual(plan, {"mode": "none", "bitrate": 0, "budget_bitrate": 0})

    def test_output_acceptance_enforces_requested_capacity_and_non_inflation(self):
        self.assertFalse(_output_size_is_valid(1001, 1000, True, False))
        self.assertFalse(_output_size_is_valid(TARGET_BYTES + 1, 100, True, True))
        self.assertTrue(_output_size_is_valid(TARGET_BYTES, 100, True, True))
        self.assertTrue(_output_size_is_valid(TARGET_BYTES + 1, 100, False, True))


if __name__ == "__main__":
    unittest.main()

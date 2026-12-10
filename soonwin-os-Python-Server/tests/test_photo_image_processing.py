"""Photo upload, processing, path integrity, and migration checks with temp data."""

import base64
import importlib.util
import io
import os
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

SERVER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_ROOT))

import config

TEST_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
TEST_DB.close()
config.get_database_uri = lambda port=5000: f"sqlite:///{TEST_DB.name}"

from app import create_app
from extensions import db
from app.models.photo import Photo
from app.routes import photo_routes
from app.utils import simple_auth_utils
from app.utils.photo_image_processing import generate_photo_variants


class FakeQueue:
    def __init__(self):
        self.tasks = []

    def add_task(self, task_type, handler_func, **handler_args):
        self.tasks.append({"task_type": task_type, "handler_func": handler_func, "handler_args": handler_args})


def make_image_bytes(fmt="JPEG", size=(3200, 1600), color=(20, 80, 130, 255)):
    mode = "RGBA" if fmt == "PNG" else "RGB"
    image = Image.new(mode, size, color)
    data = io.BytesIO()
    image.save(data, format=fmt)
    return data.getvalue()


class PhotoUploadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.temp_root = tempfile.TemporaryDirectory()
        cls.photos_root = Path(cls.temp_root.name) / "Photos"
        cls.photos_root.mkdir()
        cls.old_upload_folder = photo_routes.UPLOAD_CONFIG["IMAGE_UPLOAD_FOLDER"]
        photo_routes.UPLOAD_CONFIG["IMAGE_UPLOAD_FOLDER"] = str(cls.photos_root)
        with cls.app.app_context():
            db.create_all()

    @classmethod
    def tearDownClass(cls):
        photo_routes.UPLOAD_CONFIG["IMAGE_UPLOAD_FOLDER"] = cls.old_upload_folder
        cls.temp_root.cleanup()
        Path(TEST_DB.name).unlink(missing_ok=True)

    def setUp(self):
        self.client = self.app.test_client()
        self.queue = FakeQueue()
        with self.app.app_context():
            Photo.query.delete()
            db.session.commit()
        for path in self.photos_root.rglob("*"):
            if path.is_file():
                path.unlink()

    def _post_single(self, raw, filename):
        with patch.object(photo_routes, "get_processing_queue", return_value=self.queue), \
             patch.object(photo_routes, "get_user_role_from_token", return_value="admin"), \
             patch.object(simple_auth_utils, "get_user_role_from_token", return_value="admin"), \
             patch.object(photo_routes, "get_user_id_from_token", return_value="PHOTO_TEST"), \
             patch.object(photo_routes, "add_photo_log", return_value=None):
            return self.client.post("/api/photos", data={
                "file": (io.BytesIO(raw), filename),
                "title": "Test photo", "tags": "", "remark": "",
            }, content_type="multipart/form-data")

    def _post_batch(self, raw, title="Batch photo"):
        payload = {"files_data": [{
            "file_content": base64.b64encode(raw).decode("ascii"),
            "title": title, "tags": "", "remark": "",
        }]}
        with patch.object(photo_routes, "get_processing_queue", return_value=self.queue), \
             patch.object(photo_routes, "get_user_role_from_token", return_value="admin"), \
             patch.object(simple_auth_utils, "get_user_role_from_token", return_value="admin"), \
             patch.object(photo_routes, "get_user_id_from_token", return_value="PHOTO_TEST"), \
             patch.object(photo_routes, "add_photo_log", return_value=None):
            return self.client.post("/api/photos/batch-upload", json=payload)

    def _run_queued_task(self, task):
        with self.app.app_context():
            task["handler_func"](**task["handler_args"])

    def _photo(self, photo_id):
        with self.app.app_context():
            return Photo.query.get(photo_id).to_dict()

    def _file(self, relative_path):
        return self.photos_root / relative_path

    def test_single_large_upload_generates_webp_and_jpeg_and_keeps_paths_valid(self):
        response = self._post_single(make_image_bytes(), "large.jpg")
        self.assertEqual(response.status_code, 200, response.get_json())
        photo_id = response.get_json()["data"]["id"]
        initial = self._photo(photo_id)
        self.assertEqual(initial["normal_path"], initial["thumbnail_path"])
        self.assertIsNone(initial["original_path"])
        self.assertEqual(len(self.queue.tasks), 1)
        source = Path(self.queue.tasks[0]["handler_args"]["source_path"])
        self.assertTrue(source.is_file())

        self._run_queued_task(self.queue.tasks[0])
        completed = self._photo(photo_id)
        self.assertEqual(completed["compress_status"], "success")
        self.assertTrue(self._file(completed["thumbnail_path"]).is_file())
        self.assertTrue(self._file(completed["normal_path"]).is_file())
        self.assertTrue(self._file(completed["original_path"]).is_file())
        self.assertFalse(source.exists())
        with Image.open(self._file(completed["thumbnail_path"])) as image:
            self.assertEqual(image.format, "WEBP")
            self.assertLessEqual(max(image.size), 400)
        with Image.open(self._file(completed["normal_path"])) as image:
            self.assertEqual(image.format, "WEBP")
            self.assertLessEqual(max(image.size), 1280)
        with Image.open(self._file(completed["original_path"])) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertLessEqual(max(image.size), 2560)

    def test_batch_large_upload_uses_same_background_pipeline(self):
        response = self._post_batch(make_image_bytes(), "Batch large")
        self.assertEqual(response.status_code, 200, response.get_json())
        result = response.get_json()["results"][0]
        self.assertTrue(result["success"], result)
        self.assertEqual(len(self.queue.tasks), 1)
        before = self._photo(result["photo_id"])
        self.assertEqual(before["normal_path"], before["thumbnail_path"])
        self._run_queued_task(self.queue.tasks[0])
        after = self._photo(result["photo_id"])
        self.assertEqual(after["compress_status"], "success")
        self.assertTrue(self._file(after["normal_path"]).is_file())
        self.assertTrue(self._file(after["original_path"]).is_file())

    def test_small_jpeg_reuses_one_file_for_normal_and_original(self):
        response = self._post_single(make_image_bytes(size=(800, 500)), "small.jpg")
        self.assertEqual(response.status_code, 200, response.get_json())
        photo = self._photo(response.get_json()["data"]["id"])
        self.assertEqual(photo["normal_path"], photo["original_path"])
        self.assertEqual(len(self.queue.tasks), 0)
        self.assertTrue(self._file(photo["original_path"]).is_file())
        self.assertTrue(photo["thumbnail_path"].endswith(".webp"))

    def test_transparent_png_keeps_alpha_in_webp_and_png_original(self):
        response = self._post_single(make_image_bytes("PNG", (900, 600), (20, 80, 130, 128)), "alpha.png")
        self.assertEqual(response.status_code, 200, response.get_json())
        photo = self._photo(response.get_json()["data"]["id"])
        self.assertTrue(photo["original_path"].endswith(".png"))
        self.assertTrue(self._file(photo["original_path"]).is_file())
        with Image.open(self._file(photo["normal_path"])) as normal:
            self.assertEqual(normal.format, "WEBP")
            self.assertIn("A", normal.getbands())
        with Image.open(self._file(photo["thumbnail_path"])) as thumbnail:
            self.assertEqual(thumbnail.format, "WEBP")
            self.assertIn("A", thumbnail.getbands())

    def test_partial_variant_failure_removes_unregistered_outputs(self):
        source = self.photos_root / "partial.jpg"
        source.write_bytes(make_image_bytes())
        with patch("app.utils.photo_image_processing._save_jpeg", side_effect=RuntimeError("injected encode failure")):
            with self.assertRaises(RuntimeError):
                generate_photo_variants(str(source), str(self.photos_root), {"thumbnail", "normal", "original"})
        self.assertTrue(source.is_file())
        self.assertEqual(list(self.photos_root.glob("partial_*")), [])
        self.assertEqual(list(self.photos_root.glob(".photo-processing-*")), [])

    def test_animated_webp_is_not_flattened_to_jpeg(self):
        source = self.photos_root / "animated.webp"
        frames = [Image.new("RGBA", (120, 80), color) for color in ((255, 0, 0, 255), (0, 0, 255, 255))]
        frames[0].save(source, "WEBP", save_all=True, append_images=frames[1:], duration=[100, 120], loop=0)
        result = generate_photo_variants(str(source), str(self.photos_root), {"thumbnail", "normal", "original"})
        self.assertEqual(result["paths"]["normal"], "animated.webp")
        self.assertEqual(result["paths"]["original"], "animated.webp")
        self.assertTrue(all(not path.endswith(".jpg") for path in result["paths"].values()))
        with Image.open(self._file(result["paths"]["thumbnail"])) as thumbnail:
            self.assertEqual(thumbnail.format, "WEBP")
            self.assertEqual(thumbnail.n_frames, 2)

    def test_background_failure_keeps_source_and_registered_thumbnail(self):
        response = self._post_single(make_image_bytes(), "failure.jpg")
        self.assertEqual(response.status_code, 200, response.get_json())
        photo_id = response.get_json()["data"]["id"]
        task = self.queue.tasks[0]
        source = Path(task["handler_args"]["source_path"])
        with patch.object(photo_routes, "generate_photo_variants", side_effect=RuntimeError("injected failure")):
            self._run_queued_task(task)
        photo = self._photo(photo_id)
        self.assertEqual(photo["compress_status"], "failed")
        self.assertEqual(photo["normal_path"], photo["thumbnail_path"])
        self.assertIsNone(photo["original_path"])
        self.assertTrue(source.is_file())
        self.assertTrue(self._file(photo["thumbnail_path"]).is_file())

    def test_permanent_delete_deduplicates_paths_and_respects_other_references(self):
        path = self.photos_root / "shared.webp"
        Image.new("RGB", (30, 20), "red").save(path, "WEBP")
        with self.app.app_context():
            first = Photo(title="one", uploader="t", thumbnail_path="shared.webp", normal_path="shared.webp", original_path="shared.webp", is_deleted=1)
            second = Photo(title="two", uploader="t", thumbnail_path="shared.webp", normal_path="shared.webp", original_path="shared.webp", is_deleted=1)
            db.session.add_all([first, second]); db.session.commit()
            ids = [first.id, second.id]
        with patch.object(photo_routes, "get_user_role_from_token", return_value="admin"), \
             patch.object(simple_auth_utils, "get_user_role_from_token", return_value="admin"), \
             patch.object(photo_routes, "get_user_id_from_token", return_value="PHOTO_TEST"), \
             patch.object(photo_routes, "add_photo_log", return_value=None):
            response = self.client.delete("/api/photos/permanent-delete", json={"photo_ids": ids[:1]})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertTrue(path.is_file(), "file is still referenced by the second row")
        with patch.object(photo_routes, "get_user_role_from_token", return_value="admin"), \
             patch.object(simple_auth_utils, "get_user_role_from_token", return_value="admin"), \
             patch.object(photo_routes, "get_user_id_from_token", return_value="PHOTO_TEST"), \
             patch.object(photo_routes, "add_photo_log", return_value=None):
            response = self.client.delete("/api/photos/permanent-delete", json={"photo_ids": ids[1:]})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertFalse(path.exists())


class PhotoMigrationTests(unittest.TestCase):
    def test_dry_run_apply_idempotency_and_rollback(self):
        script_path = SERVER_ROOT / "tools" / "migrate_photo_originals.py"
        spec = importlib.util.spec_from_file_location("migrate_photo_originals", script_path)
        migration = importlib.util.module_from_spec(spec)
        assert spec.loader
        spec.loader.exec_module(migration)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            photos = root / "Photos"
            photos.mkdir()
            db_path = root / "oa.sqlite3"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE photos (id INTEGER PRIMARY KEY, original_path TEXT, normal_path TEXT, thumbnail_path TEXT, is_deleted INTEGER)")
            Image.new("RGB", (120, 80), "blue").save(photos / "browse.webp", "WEBP")
            Image.new("RGB", (100, 60), "green").save(photos / "existing.jpg", "JPEG")
            conn.executemany("INSERT INTO photos VALUES (?, ?, ?, ?, ?)", [
                (1, "browse.webp", "browse.webp", "browse.webp", 1),
                (2, None, "existing.jpg", "existing.jpg", 0),
                (3, "existing.jpg", "existing.jpg", "existing.jpg", 0),
            ])
            conn.commit(); conn.close()

            with patch.object(sys, "argv", ["migrate_photo_originals.py", "--db", str(db_path), "--photos-root", str(photos)]):
                self.assertEqual(migration.main(), 0)
            conn = sqlite3.connect(db_path)
            self.assertEqual(conn.execute("SELECT original_path FROM photos WHERE id=1").fetchone()[0], "browse.webp")
            self.assertEqual(len(list(photos.rglob("*.jpg"))), 1)
            conn.close()

            manifest = root / "apply-map.json"
            with patch.object(sys, "argv", ["migrate_photo_originals.py", "--db", str(db_path), "--photos-root", str(photos), "--apply", "--manifest", str(manifest), "--backup-dir", str(root / "backups")]):
                self.assertEqual(migration.main(), 0)
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "applied")
            new_jpg = payload["mappings"][0]["new_path"]
            self.assertTrue((photos / new_jpg).is_file())

            second_manifest = root / "second-map.json"
            with patch.object(sys, "argv", ["migrate_photo_originals.py", "--db", str(db_path), "--photos-root", str(photos), "--apply", "--manifest", str(second_manifest), "--backup-dir", str(root / "backups")]):
                self.assertEqual(migration.main(), 0)
            second = json.loads(second_manifest.read_text(encoding="utf-8"))
            self.assertEqual(second["mappings"], [])

            with patch.object(sys, "argv", ["migrate_photo_originals.py", "--db", str(db_path), "--photos-root", str(photos), "--rollback", str(manifest), "--backup-dir", str(root / "backups")]):
                self.assertEqual(migration.main(), 0)
            conn = sqlite3.connect(db_path)
            self.assertEqual(conn.execute("SELECT original_path FROM photos WHERE id=1").fetchone()[0], "browse.webp")
            conn.close()
            self.assertTrue((photos / new_jpg).is_file(), "rollback retains derived files")


class PhotoFrontendContractTests(unittest.TestCase):
    def test_list_detail_and_original_use_lazy_tiered_paths(self):
        frontend_file = SERVER_ROOT.parent / "soonwin-oa-VUE-FrontEnd" / "src" / "views" / "PhotoManagementView.vue"
        source = frontend_file.read_text(encoding="utf-8")
        list_markup = source.split("<!-- 照片详情对话框 -->", 1)[0]
        detail_markup = source.split("<!-- 照片详情对话框 -->", 1)[1].split("</template>", 1)[0]
        self.assertIn("${photo.thumbnail_path}", list_markup)
        self.assertNotIn("${photo.normal_path}", list_markup)
        self.assertIn(':src="detailImageUrl"', detail_markup)
        self.assertIn("photo?.normal_path || photo?.thumbnail_path", source)
        self.assertIn("? photo?.thumbnail_path", source)
        self.assertIn("photoAssetUrl(thumbnailPath)", source)
        self.assertIn("selectedPhoto.value.original_path", source)
        self.assertIn("window.open(originalImageUrl, '_blank')", source)


if __name__ == "__main__":
    unittest.main()

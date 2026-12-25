import tempfile
import time
import unittest
from pathlib import Path

from claude_projects.status_store import DEFAULT_DIR, DIR_ENV, StatusStore, default_dir

GUID = "BBC7D22E-EDB1-4E6F-8E35-B4B0F2AB9FA0"


class StatusStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "nested" / "status"
        self.store = StatusStore(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_then_read_round_trips_with_timestamp(self):
        before = time.time()
        self.store.write(GUID, {"status": "working", "project_dir": "/p"})
        record = self.store.read(GUID)
        self.assertEqual((record["status"], record["project_dir"]), ("working", "/p"))
        self.assertGreaterEqual(record["updated"], before)

    def test_write_replaces_the_previous_record(self):
        self.store.write(GUID, {"status": "working", "extra": 1})
        self.store.write(GUID, {"status": "idle"})
        self.assertNotIn("extra", self.store.read(GUID))

    def test_read_missing_record_is_none(self):
        self.assertIsNone(self.store.read(GUID))

    def test_read_corrupt_record_is_none(self):
        self.dir.mkdir(parents=True)
        for text in ("{not json", "[1, 2]"):
            with self.subTest(text=text):
                (self.dir / f"{GUID}.json").write_text(text)
                self.assertIsNone(self.store.read(GUID))

    def test_delete_removes_and_tolerates_missing(self):
        self.store.write(GUID, {"status": "idle"})
        self.store.delete(GUID)
        self.store.delete(GUID)
        self.assertIsNone(self.store.read(GUID))

    def test_rejects_ids_that_could_escape_the_directory(self):
        for bad in ("../evil", "a/b", "", "x.json"):
            with self.subTest(session_id=bad):
                self.assertRaises(ValueError, self.store.write, bad, {"status": "idle"})
                self.assertIsNone(self.store.read(bad))

    def test_write_leaves_no_temp_files(self):
        self.store.write(GUID, {"status": "idle"})
        self.assertEqual([path.name for path in self.dir.iterdir()], [f"{GUID}.json"])

    def test_records_lists_every_readable_record_by_name(self):
        self.store.write("a1", {"type": "Explore"})
        self.store.write("b2", {"type": "Plan"})
        (self.dir / "bad.json").write_text("{not json")
        self.assertEqual({name: record["type"] for name, record in self.store.records().items()},
                         {"a1": "Explore", "b2": "Plan"})

    def test_records_of_a_missing_directory_is_empty(self):
        self.assertEqual(self.store.records(), {})

    def test_clear_removes_every_record_and_the_directory(self):
        self.store.write("a1", {})
        self.store.write("b2", {})
        self.store.clear()
        self.store.clear()
        self.assertFalse(self.dir.exists())

    def test_child_is_a_store_in_a_folder_named_after_the_record(self):
        self.store.child(GUID).write("a1", {"type": "Explore"})
        self.assertTrue((self.dir / GUID / "a1.json").is_file())
        self.assertIsNone(self.store.read(GUID))

    def test_child_rejects_names_that_could_escape_the_directory(self):
        self.assertRaises(ValueError, self.store.child, "../evil")


class DefaultDirTest(unittest.TestCase):
    def test_env_override(self):
        self.assertEqual(default_dir({DIR_ENV: "/tmp/x"}), Path("/tmp/x"))

    def test_default_location(self):
        self.assertEqual(default_dir({}), DEFAULT_DIR)
        self.assertEqual(default_dir({DIR_ENV: ""}), DEFAULT_DIR)


if __name__ == "__main__":
    unittest.main()

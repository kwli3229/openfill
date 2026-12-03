"""Named cloud services preserve endpoint-bound credentials without exposing them."""

import copy
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from openfill.config import Settings


class CloudProfileFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "config.json"
        self.s = Settings(backend="cloud")
        self.s.set_cloud("openai", "https://first.example/v1", "model-a", "first-secret")
        self.s.cloud_api = "chat"
        self.s.cloud_mask_mode = "overlay"
        self.s.request_timeout = 83

    def migrated(self):
        self.s.save(self.path)
        self.assertEqual(self.s.cloud_profiles, [])
        s = Settings.load(self.path)
        rows = s.cloud_profile_list()
        self.assertEqual(rows[0]["name"], "Current service")
        return s


class CloudProfilesTests(CloudProfileFixture):
    def test_legacy_migration_and_two_endpoint_keys_roundtrip(self):
        s = self.migrated()
        first = s.cloud_profile_id
        self.assertEqual(s.cloud_profiles[0]["cloud_key_for"], s.cloud_key_for)
        s.set_cloud("openai", "https://second.example/v1", "model-b", "second-secret")
        s.request_timeout = 21
        second = s.save_cloud_profile("Second")
        s.activate_cloud_profile(first)
        self.assertEqual(
            (s.cloud_api_key, s.request_timeout, s.cloud_api, s.cloud_mask_mode),
            ("first-secret", 83, "chat", "overlay"),
        )
        s.save(self.path)
        s = Settings.load(self.path)
        self.assertIsInstance(s.cloud_profiles, list)
        s.activate_cloud_profile(second)
        self.assertEqual((s.cloud_api_key, s.request_timeout), ("second-secret", 21))
        self.assertTrue(s.cloud_key_usable)
        s.set_cloud("openai", "https://third.example/v1", "model-c")
        self.assertFalse(s.cloud_key_usable)
        s.save(self.path)
        s.activate_cloud_profile(first)
        s.activate_cloud_profile(second)
        self.assertEqual(s.cloud_api_key, "second-secret")
        self.assertFalse(s.cloud_key_usable)

    def test_outgoing_edits_sync_and_replace_cannot_mutate_live_profiles(self):
        s = self.migrated()
        first = s.cloud_profile_id
        trial = replace(s)
        duplicate = trial.duplicate_cloud_profile(first, "Copy")
        self.assertEqual(trial.cloud_profile_id, duplicate)
        self.assertEqual(len(s.cloud_profiles), 1)
        trial.cloud_model = "edited"
        trial.request_timeout = 19
        trial.activate_cloud_profile(first)
        self.assertEqual(trial.cloud_profiles[1]["cloud_model"], "edited")
        self.assertEqual(s.cloud_profiles[0]["request_timeout"], 83)
        trial.cloud_model = "saved-edit"
        trial.save(self.path)
        self.assertEqual(Settings.load(self.path).cloud_profiles[0]["cloud_model"], "saved-edit")
        self.assertEqual(s.cloud_profiles[0]["cloud_model"], "model-a")

    def test_duplicate_delete_and_invalid_operations_are_atomic(self):
        s = self.migrated()
        first = s.cloud_profile_id
        duplicate = s.duplicate_cloud_profile(first, "Copy")
        self.assertEqual(s.cloud_api_key, "first-secret")
        self.assertTrue(s.cloud_key_usable)
        s.delete_cloud_profile(duplicate)
        self.assertEqual(s.cloud_profile_id, first)
        for operation in (
            lambda: s.delete_cloud_profile(first),
            lambda: s.activate_cloud_profile("missing"),
            lambda: s.delete_cloud_profile("missing"),
            lambda: s.duplicate_cloud_profile("missing", "Copy"),
            lambda: s.save_cloud_profile("Name", "missing"),
            lambda: s.save_cloud_profile(" "),
            lambda: s.save_cloud_profile("n" * 101),
            lambda: s.activate_cloud_profile("x" * 65),
        ):
            before = copy.deepcopy(s)
            with self.assertRaises(ValueError):
                operation()
            self.assertEqual(s, before)

    def test_sanitized_metadata_and_repr(self):
        s = self.migrated()
        s.cloud_url = "https://user:password@first.example/v1?token=hidden#fragment"
        s.sync_cloud_profile()
        rows = s.cloud_profile_list()
        text = json.dumps(rows)
        for secret in ("first-secret", "password", "hidden", "cloud_api_key", "cloud_key_for"):
            self.assertNotIn(secret, text)
        self.assertNotIn("first-secret", repr(s))
        rows[0]["name"] = "Mutated"
        self.assertEqual(s.cloud_profile_list()[0]["name"], "Current service")

    def test_structured_loading_rejects_bad_records_and_keeps_flat_settings(self):
        s = self.migrated()
        s.save(self.path)
        valid = json.loads(self.path.read_text())
        for profiles in (
            "not-a-list",
            [{}],
            [dict(valid["cloud_profiles"][0], request_timeout=-1)],
            [dict(valid["cloud_profiles"][0], cloud_api_key=42)],
            valid["cloud_profiles"] * 2,
        ):
            data = dict(valid, cloud_profiles=profiles)
            self.path.write_text(json.dumps(data))
            loaded = Settings.load(self.path)
            self.assertEqual(loaded.cloud_profiles, [])
            self.assertEqual(loaded.cloud_api_key, "first-secret")
            self.assertTrue(loaded.load_problem)
            before = self.path.read_bytes()
            with self.assertRaises(OSError):
                loaded.save(self.path)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(loaded.cloud_profile_list()[0]["name"], "Current service")

    def test_unsaved_migration_id_survives_reload_and_secret_changes(self):
        self.s.save(self.path)
        first = Settings.load(self.path)
        second = Settings.load(self.path)
        self.assertEqual(first.cloud_profile_list()[0]["id"], second.cloud_profile_list()[0]["id"])
        self.s.set_cloud("openai", "https://different.example/v1", "model", "different-secret")
        self.s.save(self.path)
        third = Settings.load(self.path)
        self.assertEqual(first.cloud_profile_id, third.cloud_profile_list()[0]["id"])


class CloudProfileApiTests(CloudProfileFixture):
    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photocraft"))
        self.addCleanup(sys.path.pop, 0)
        from openfill_photocraft.web import Api

        self.s.cloud_profile_list()
        self.s.save(self.path)
        self.app = SimpleNamespace(
            settings=self.s, paths=SimpleNamespace(config=self.path), uses_cloud=True, reload_settings=mock.Mock()
        )
        self.svc = SimpleNamespace(app=self.app, busy=mock.Mock(return_value=False))
        self.api = Api(self.svc)

    def post(self, **body):
        return self.api.post("/api/cloud/profiles", body)

    def assert_refused(self, body, path="/api/cloud/profiles"):
        before = copy.deepcopy(self.s)
        disk = self.path.read_bytes()
        with self.assertRaises((ValueError, OSError)):
            self.api.post(path, body)
        self.assertEqual(self.s, before)
        self.assertEqual(self.path.read_bytes(), disk)

    def test_api_save_switch_duplicate_delete_and_secrets(self):
        first = self.s.cloud_profile_id
        out = self.post(
            action="save",
            id="",
            name="Second",
            expected_profile_id=first,
            cloud_provider="openai",
            cloud_url="https://second.example/v1",
            cloud_model="model-b",
            cloud_mask_mode="second_image",
            cloud_api_key="second-secret",
            request_timeout=24,
        )
        second = out["cloud_profile_id"]
        self.assertNotEqual(first, second)
        self.assertNotIn("first-secret", json.dumps(out))
        self.assertNotIn("second-secret", json.dumps(out))
        self.post(action="activate", id=first)
        self.assertEqual(self.s.cloud_api_key, "first-secret")
        out = self.post(action="duplicate", id=second, name="Copy")
        self.assertNotEqual(out["cloud_profile_id"], second)
        self.assertEqual(self.s.cloud_api_key, "second-secret")
        self.post(action="delete", id=out["cloud_profile_id"])
        self.assertEqual(self.s.cloud_profile_id, first)
        self.assertEqual(self.app.reload_settings.call_count, 4)

    def test_busy_stale_invalid_and_failed_disk_save_leave_state_unchanged(self):
        self.svc.busy.return_value = True
        self.assert_refused({"action": "save", "name": "Busy"})
        self.svc.busy.return_value = False
        self.assert_refused({"action": "save", "name": "Stale", "expected_profile_id": "old"})
        self.assert_refused({"steps": 34, "cloud_profile_id": "old"}, "/api/settings")
        for fields in (
            {"request_timeout": -1},
            {"request_timeout": 1.5},
            {"cloud_provider": "unknown"},
            {"cloud_mask_mode": "unknown"},
            {"cloud_url": "https://other.example/v1", "cloud_api_key": ""},
        ):
            self.assert_refused({"action": "save", "name": "Bad", **fields})
        self.assert_refused({"action": "activate", "id": "unknown"})
        with mock.patch.object(Settings, "save", side_effect=OSError("disk full")):
            self.assert_refused({"action": "duplicate", "id": self.s.cloud_profile_id, "name": "Copy"})
        self.app.reload_settings.assert_not_called()

    def test_blank_key_preserves_same_endpoint_and_ordinary_settings_sync(self):
        profile_id = self.s.cloud_profile_id
        self.post(action="save", id=profile_id, name="Renamed", cloud_api_key="", request_timeout=17)
        self.assertEqual(self.s.cloud_api_key, "first-secret")
        self.api.post(
            "/api/settings",
            {
                "cloud_profile_id": profile_id,
                "cloud_model": "ordinary-edit",
                "request_timeout": 11,
                "cloud_api_key": "",
            },
        )
        saved = Settings.load(self.path)
        record = saved.cloud_profiles[0]
        self.assertEqual(
            (record["cloud_model"], record["request_timeout"], record["cloud_api_key"]),
            ("ordinary-edit", 11, "first-secret"),
        )


if __name__ == "__main__":
    unittest.main()

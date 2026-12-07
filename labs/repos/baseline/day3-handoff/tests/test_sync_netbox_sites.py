"""Test site comparison and local write boundaries without a live NetBox."""

import json
import sys
import unittest
from contextlib import nullcontext
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from requests import Response


class AbortScript(Exception):
    pass


class ValidationError(Exception):
    pass


class IntegrityError(Exception):
    pass


def stub(module_name, **members):
    module = ModuleType(module_name)
    vars(module).update(members)
    return module


with patch.dict(sys.modules, {
    "dcim.models": stub("dcim.models", Site=Mock()),
    "django.core.exceptions": stub("django.core.exceptions", ValidationError=ValidationError),
    "django.db": stub("django.db", IntegrityError=IntegrityError, router=Mock(),
                      transaction=SimpleNamespace(atomic=Mock(side_effect=lambda **kw: nullcontext()))),
    "django.forms": stub("django.forms", PasswordInput=Mock()),
    "extras.scripts": stub("extras.scripts", Script=object, StringVar=Mock()),
    "utilities.exceptions": stub("utilities.exceptions", AbortScript=AbortScript),
}):
    from scripts import sync_netbox_sites as sync


def record(slug, description="", local_id=None, status="active"):
    return sync.SiteRecord(slug=slug, name=slug.title(), description=description, status=status, local_id=local_id)


class FakeNetBox:
    """An in-memory site inventory with a log of each local write."""

    database = "default"

    def __init__(self, name, sites):
        self.name = name
        self.endpoint = SimpleNamespace(hostname="remote.example.test")
        self.sites = sites
        self.writes = []

    def records(self):
        return iter(self.sites)

    def can_write(self, change):
        return True

    def write(self, change):
        slug = change.desired.slug
        current = change.current
        self.writes.append((slug, change.action, change.fields))
        if current:
            site = current.model_copy(update=change.fields)
            self.sites[self.sites.index(current)] = site
        else:
            site = change.desired.model_copy(update={"local_id": 21})
            self.sites.append(site)
        return site


class SitePlanTests(unittest.TestCase):
    def setUp(self):
        self.source = FakeNetBox("remote", [record("sydney", "App office"), record("perth", "Planned office")])
        self.target = FakeNetBox("local", [record("sydney", "Old office", 17), record("local", "Local lab", 18)])
        self.script = sync.SyncNetBoxSites()
        self.script.request = SimpleNamespace(user=SimpleNamespace(is_authenticated=True))
        self.script.log_info = Mock()
        self.script.log_success = Mock()
        self.inputs = {"source_url": "https://remote.example.test", "source_token": "fake-token"}

    def run_job(self, commit):
        with (
            patch.object(sync, "RemoteNetBox", return_value=self.source),
            patch.object(sync, "LocalNetBox", return_value=self.target),
        ):
            return self.script.run(self.inputs, commit)

    def test_preview_and_commit_uses_local_ids_and_keeps_local_only_sites(self):
        preview = self.run_job(commit=False)
        self.assertIn("UPDATE site sydney (local ID 17)", preview)
        self.assertIn("CREATE site perth", preview)
        self.assertIn("1 to create, 1 to update, 0 to delete, 0 skipped", preview)
        self.assertNotIn(self.inputs["source_token"], preview)
        self.assertFalse(self.target.writes)

        # Commit obtains fresh source values instead of reusing the preview.
        self.source.sites[0] = record("sydney", "Updated office")
        output = self.run_job(commit=True)
        self.assertIn("Result: 2 verified, 0 skipped.", output)
        self.assertIn(("sydney", "update", {"description": "Updated office"}), self.target.writes)
        self.assertEqual([site.slug for site in self.target.sites], ["sydney", "local", "perth"])
        self.assertIn("0 to create, 0 to update, 0 to delete", self.run_job(commit=False))
        self.assertFalse(self.source.writes)

    def test_description_and_status_changes_use_diffsync_field_values(self):
        self.source.sites[0] = record("sydney", "Renovation", status="planned")
        changes = sync.compare(self.source, self.target)
        update = next(change for change in changes if change.action == "update")
        self.assertEqual(update.fields, {"description": "Renovation", "status": "planned"})

    def test_multiple_sites_with_same_slug_stop_the_plan(self):
        for client in (self.source, self.target):
            with self.subTest(client=client.name):
                client.sites.append(record("sydney"))
                with self.assertRaisesRegex(sync.SyncError, "multiple sites have slug"):
                    sync.compare(self.source, self.target)
                client.sites.pop()

    def test_missing_add_permission_skips_create_but_updates_existing_site(self):
        with patch.object(self.target, "can_write", side_effect=lambda change: change.permission == "change"):
            output = self.run_job(commit=True)
        self.assertIn("SKIPPED: site perth: missing local add permission", output)
        self.assertIn("Result: 1 verified, 1 skipped.", output)
        self.assertEqual(self.target.writes, [("sydney", "update", {"description": "App office"})])

    def test_model_rejection_skips_one_site_and_continues(self):
        write = self.target.write

        def write_eligible(change):
            if change.desired.slug == "perth":
                raise sync.RecordRejected("NetBox validation failed for status")
            return write(change)

        with patch.object(self.target, "write", side_effect=write_eligible):
            output = self.run_job(commit=True)
        self.assertIn("SKIPPED ON APPLY: site perth: NetBox validation failed for status", output)
        self.assertIn("Result: 1 verified, 1 skipped.", output)

    def test_write_failure_rolls_back_and_emits_no_success_receipts(self):
        atomic = MagicMock()
        with (
            patch.object(sync.transaction, "atomic", return_value=atomic),
            patch.object(self.target, "write", side_effect=IntegrityError),
        ):
            with self.assertRaisesRegex(AbortScript, "rolled back"):
                self.run_job(commit=True)
        self.assertIs(atomic.__exit__.call_args.args[0], sync.SyncError)
        self.script.log_success.assert_not_called()

    def test_readback_mismatch_aborts_without_success_receipts(self):
        with patch.object(self.target, "write", return_value=record("sydney", "Wrong", 17)):
            with self.assertRaisesRegex(AbortScript, "saved values did not match"):
                self.run_job(commit=True)
        self.script.log_success.assert_not_called()


class LocalWriteTests(unittest.TestCase):
    def setUp(self):
        timestamp = datetime(2026, 11, 1, tzinfo=timezone.utc)
        self.user = Mock()
        self.site_model = Mock()
        self.patch = patch.object(sync, "Site", self.site_model)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        sync.router.db_for_write.return_value = "default"
        self.target = sync.LocalNetBox(self.user)
        self.manager = self.site_model.objects.using.return_value
        self.allowed = MagicMock()
        self.manager.restrict.return_value = self.allowed
        self.site = Mock(pk=17, slug="sydney", description="Before", status="active",
                         created=timestamp, last_updated=timestamp)
        self.site.name = "Sydney"
        self.allowed.select_for_update.return_value.filter.return_value.first.return_value = self.site
        self.change = sync.Change(record("sydney", "Reviewed"), sync.SiteRecord.from_local(self.site),
                                  {"description": "Reviewed"})

    def test_update_locks_validates_and_rechecks_local_permissions(self):
        saved = self.target.write(self.change)
        self.user.has_perm.assert_called_with("dcim.change_site")
        self.manager.restrict.assert_any_call(self.user, "change")
        self.manager.restrict.assert_any_call(self.user, "view")
        self.allowed.select_for_update.assert_called_once()
        self.site.snapshot.assert_called_once()
        self.site.full_clean.assert_called_once()
        self.site.save.assert_called_once_with(using="default")
        self.site.refresh_from_db.assert_called_once_with(using="default")
        self.assertEqual((saved.local_id, saved.description), (17, "Reviewed"))

    def test_stale_local_change_aborts_before_save(self):
        self.site.last_updated = datetime(2026, 12, 1, tzinfo=timezone.utc)
        with self.assertRaisesRegex(sync.SyncError, "local site changed"):
            self.target.write(self.change)
        self.site.save.assert_not_called()

    def test_model_validation_is_reported_without_exposing_record_details(self):
        error = ValidationError()
        error.message_dict = {"name": ["A conflicting site the user may not view"]}
        self.site.full_clean.side_effect = error
        with self.assertRaises(sync.RecordRejected) as raised:
            self.target.write(self.change)
        self.assertEqual(str(raised.exception), "NetBox validation failed for name")
        self.site.save.assert_not_called()


class ClientTests(unittest.TestCase):
    @staticmethod
    def reply(payload, status=200, location=None):
        def send(request, **kwargs):
            response = Response()
            response.status_code = status
            response.request = request
            response.url = request.url
            response._content = json.dumps(payload).encode("utf-8")
            if location:
                response.headers["Location"] = location
            return response

        return send

    def test_credentials_cannot_follow_cross_origin_pagination(self):
        client = sync.RemoteNetBox("https://remote.example.test", "fake")
        with patch.object(sync.Session, "send") as send:
            with self.assertRaisesRegex(sync.SyncError, "outside the source API"):
                client.api.http_session.get("https://other.example.test/api/dcim/sites/")
            send.assert_not_called()

    def test_remote_requests_use_get_and_never_write(self):
        client = sync.RemoteNetBox("https://remote.example.test", "nbt_example.test")
        page = {"count": 0, "results": [], "next": None}
        with patch.object(sync.Session, "send", side_effect=self.reply(page)) as send:
            self.assertEqual(list(client.records()), [])
            request = send.call_args.args[0]
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.headers["Authorization"], "Bearer nbt_example.test")
            self.assertEqual(send.call_args.kwargs["timeout"], 30)
            self.assertFalse(send.call_args.kwargs["allow_redirects"])
            with self.assertRaisesRegex(sync.SyncError, "allows only reads"):
                client.api.http_session.post("https://remote.example.test/api/dcim/sites/")
            self.assertEqual(send.call_count, 1)

    def test_remote_pagination_loads_sites_and_status_values(self):
        client = sync.RemoteNetBox("https://remote.example.test", "legacy-token")
        first = {"id": 1, "slug": "sydney", "name": "Sydney", "description": "Office",
                 "status": {"value": "active", "label": "Active"}}
        second = {"id": 2, "slug": "perth", "name": "Perth", "description": "",
                  "status": {"value": "planned", "label": "Planned"}}
        pages = iter([
            {"count": 2, "results": [first], "next": "https://remote.example.test/api/dcim/sites/?offset=1"},
            {"count": 2, "results": [second], "next": None},
        ])

        def next_page(request, **kwargs):
            return self.reply(next(pages))(request, **kwargs)

        with patch.object(sync.Session, "send", side_effect=next_page) as send:
            sites = list(client.records())
            self.assertEqual([(site.slug, site.status) for site in sites], [("sydney", "active"), ("perth", "planned")])
            self.assertEqual(sites[0].description, "Office")
            self.assertEqual(send.call_count, 2)
            self.assertIn("offset=1", send.call_args.args[0].url)
            self.assertEqual(send.call_args.args[0].headers["Authorization"], "Token legacy-token")

    def test_remote_redirect_fails_without_following_it(self):
        client = sync.RemoteNetBox("https://remote.example.test", "nbt_example.test")
        redirect = self.reply({}, status=302, location="https://other.example.test/")
        with patch.object(sync.Session, "send", side_effect=redirect) as send:
            with self.assertRaisesRegex(sync.SyncError, "redirected the request"):
                list(client.records())
            send.assert_called_once()

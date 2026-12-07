"""Preview or copy site records from a remote NetBox into this instance.

Install DiffSync and pynetbox in the NetBox web and worker Python environments.
A Git Data Source copies the script file. Packages are installed separately.

Start at run(). It loads the same SiteRecord model from both instances, asks
DiffSync what would change, and shows a plan. With Commit enabled, it saves
eligible changes through the local NetBox ORM and verifies the saved values.

The site slug is the shared key. This lab copies name, description, and
status. Relationships and other fields stay local. There are no deletes.
"""

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

import pynetbox
from dcim.models import Site
from diffsync import Adapter, DiffSyncModel
from diffsync.enum import DiffSyncFlags
from diffsync.exceptions import ObjectAlreadyExists
from django.core.exceptions import ValidationError
from django.db import IntegrityError, router, transaction
from django.forms import PasswordInput
from extras.scripts import Script, StringVar
from pynetbox.core.query import ContentError, RequestError
from requests import Session
from requests.exceptions import RequestException
from utilities.exceptions import AbortScript


class SyncError(Exception):
    """A job error that can be shown to the operator."""


class RecordRejected(SyncError):
    """NetBox rejected a site during model validation before saving."""


class SourceSession(Session):
    """Send the source token only to the selected NetBox API.

    pynetbox follows page links from the API. Check those links before sending
    a request and stop if the server redirects or repeats a page.
    """

    def __init__(self, endpoint):
        super().__init__()
        self.origin = (endpoint.scheme, endpoint.hostname, endpoint.port or 443)
        self.api_path = endpoint.path.rstrip("/") + "/api/"
        self.seen_urls = set()

    def send(self, request, **kwargs):
        """Validate prepared requests, including URLs returned by pagination."""
        url = urlsplit(request.url)
        if request.method != "GET":
            raise SyncError("The remote NetBox source allows only reads.")
        if (
            (url.scheme, url.hostname, url.port or 443) != self.origin
            or url.username is not None
            or url.password is not None
            or not url.path.startswith(self.api_path)
        ):
            raise SyncError("Remote pagination returned a URL outside the source API.")
        if request.url in self.seen_urls:
            raise SyncError("Remote NetBox returned a repeated pagination URL. Preview again.")
        self.seen_urls.add(request.url)
        kwargs.update(timeout=30, allow_redirects=False)
        response = super().send(request, **kwargs)
        if 300 <= response.status_code < 400:
            raise SyncError("Remote NetBox redirected the request. Enter its final HTTPS URL.")
        return response


class RemoteNetBox:
    """Read the remote NetBox inventory with pynetbox."""

    name = "remote source"

    def __init__(self, base_url, token):
        base_url = base_url.strip().rstrip("/")
        self.endpoint = urlsplit(base_url)
        if (
            self.endpoint.scheme != "https" or not self.endpoint.hostname
            or self.endpoint.username is not None or self.endpoint.password is not None
            or self.endpoint.query or self.endpoint.fragment
        ):
            raise SyncError("Provide a clean HTTPS URL for the remote NetBox.")
        if not token:
            raise SyncError("Enter a remote NetBox API token.")
        self.api = pynetbox.api(base_url, token=token)
        self.api.http_session = SourceSession(self.endpoint)

    def records(self):
        """Read the remote site pages and return the fields used in the demo."""
        self.api.http_session.seen_urls.clear()
        seen_ids = set()
        try:
            for record in self.api.dcim.sites.filter(ordering="id"):
                # Keep nested values like {"id": 7, "name": "Lab"} for lookups.
                row = dict(record)
                record_id = row["id"]
                if record_id in seen_ids:
                    raise SyncError(f"{self.name}: repeated site ID while paginating. Preview again.")
                seen_ids.add(record_id)
                yield SiteRecord(
                    slug=row["slug"],
                    name=row["name"],
                    description=row["description"],
                    status=row["status"]["value"],
                )
        except RequestError as exc:
            raise SyncError(f"Remote NetBox API returned HTTP {exc.req.status_code}.") from None
        except (ContentError, RequestException):
            raise SyncError("Remote NetBox API request failed. Check the URL, TLS and connectivity.") from None

class SiteRecord(DiffSyncModel):
    """The site model shared by the remote and local adapters."""

    _modelname = "site"
    _identifiers = ("slug",)
    _attributes = ("name", "description", "status")
    slug: str
    name: str
    description: str
    status: str

    # These fields help us save and verify a local row. DiffSync ignores them.
    local_id: int | None = None
    created: datetime | None = None
    last_updated: datetime | None = None

    @classmethod
    def from_local(cls, obj):
        """Read the same comparison fields from a local NetBox site."""
        return cls(
            slug=obj.slug, name=obj.name, description=obj.description, status=obj.status,
            local_id=obj.pk, created=obj.created, last_updated=obj.last_updated,
        )


class SiteSnapshot(Adapter):
    """An adapter holds the sites from one instance in memory."""

    site = SiteRecord
    top_level = ("site",)

    def load(self, client):
        for record in client.records():
            try:
                self.add(record)
            except ObjectAlreadyExists:
                raise SyncError(f"{client.name}: multiple sites have slug {record.slug!r}.") from None


@dataclass(frozen=True)
class Change:
    """The desired site, its current local row, and the fields to write."""

    desired: SiteRecord
    current: SiteRecord | None
    fields: dict[str, str]

    @property
    def action(self):
        return "create" if self.current is None else "update"

    @property
    def permission(self):
        return "add" if self.current is None else "change"


class LocalNetBox:
    """Read and write sites under the permissions of the operator running the job."""

    name = "local NetBox"

    def __init__(self, user):
        self.user = user
        self.database = router.db_for_write(Site)

    def records(self):
        sites = Site.objects.using(self.database).restrict(self.user, "view")
        for site in sites.iterator():
            yield SiteRecord.from_local(site)

    def can_write(self, change):
        return self.user.has_perm(f"dcim.{change.permission}_site")

    def write(self, change):
        """Save one site and return the record read back from the database."""
        slug = change.desired.slug
        if not self.can_write(change):
            raise SyncError(f"{slug}: local {change.permission} permission was lost.")

        sites = Site.objects.using(self.database)
        allowed = sites.restrict(self.user, change.permission)
        current = change.current
        if current is None:
            site = Site(slug=slug, **change.fields)
        else:
            # Hold the row lock while checking whether this plan is still current.
            site = allowed.select_for_update().filter(pk=current.local_id).first()
            if site is None or (site.created, site.last_updated) != (current.created, current.last_updated):
                raise SyncError(f"{slug}: the local site changed. Preview again.")
            site.snapshot()
            for field, value in change.fields.items():
                setattr(site, field, value)

        try:
            site.full_clean()
        except ValidationError as exc:
            # Raw validation messages can contain details of restricted records.
            fields = ", ".join(sorted(getattr(exc, "message_dict", {})))
            reason = f"NetBox validation failed for {fields}" if fields else "NetBox model validation failed"
            raise RecordRejected(reason) from None
        site.save(using=self.database)

        # Check object restrictions on the saved version as well as the old row.
        if not allowed.filter(pk=site.pk).exists() or not sites.restrict(self.user, "view").filter(pk=site.pk).exists():
            raise SyncError(f"{slug}: the saved site is outside your local permissions.")
        site.refresh_from_db(using=self.database)
        return SiteRecord.from_local(site)


def compare(source, target):
    """Ask DiffSync for the changes that would make local sites match the source."""
    remote = SiteSnapshot(name=source.name)
    local = SiteSnapshot(name=target.name)
    remote.load(source)
    local.load(target)

    # Local-only sites stay in place.
    diff = local.diff_from(remote, flags=DiffSyncFlags.SKIP_UNMATCHED_DST)
    changes = []
    for item in diff.get_children():
        if item.action in ("create", "update"):
            slug = item.keys["slug"]
            # DiffSync's "+" values are the values to write on the destination.
            values = item.get_attrs_diffs()["+"]
            changes.append(Change(remote.get(SiteRecord, slug), local.get_or_none(SiteRecord, slug), values))
    return changes


def render_plan(ready, skipped):
    """Show proposed field changes and skip reasons in the job's Output tab."""
    lines = []
    for change in ready:
        local = change.current
        row_id = f" (local ID {local.local_id})" if local else ""
        lines.append(f"{change.action.upper()} site {change.desired.slug}{row_id}")
        for field, value in change.fields.items():
            before = getattr(local, field) if local else None
            lines.append(f"  {field}: {before!r} -> {value!r}")
    lines.extend(f"SKIPPED: {reason}" for reason in skipped)
    creates = sum(change.action == "create" for change in ready)
    lines.append(f"Plan: {creates} to create, {len(ready) - creates} to update, 0 to delete, {len(skipped)} skipped.")
    return "\n".join(lines)


def apply(ready, target):
    """Save eligible changes and verify the stored values before reporting success."""
    verified, rejected = [], []
    if not ready:
        return verified, rejected
    with transaction.atomic(using=target.database):
        for change in ready:
            slug = change.desired.slug
            try:
                saved = target.write(change)
            except RecordRejected as exc:
                rejected.append(f"site {slug}: {exc}.")
                continue
            except (IntegrityError, ValidationError):
                raise SyncError(f"site {slug}: local save failed. The sync was rolled back.") from None
            if saved.slug != slug or saved.get_attrs() != change.desired.get_attrs():
                raise SyncError(f"site {slug}: saved values did not match the plan.")
            verified.append(f"Verified {change.action}: site {slug} (local ID {saved.local_id}).")
    return verified, rejected


class SyncNetBoxSites(Script):
    """Run the one-way site comparison or apply it to this instance."""

    source_url = StringVar(label="Remote NetBox URL", description="HTTPS base URL of the source instance.")
    source_token = StringVar(label="Remote API token", widget=PasswordInput, description="Use a read-only token.")

    class Meta:
        name = "Sync sites from remote NetBox"
        description = "Preview or copy site names, descriptions, and statuses into this NetBox instance."
        commit_default = False
        scheduling_enabled = False
        job_timeout = 300

    def run(self, data, commit):
        """Compare the two site inventories and write only when Commit is enabled."""
        try:
            user = getattr(self.request, "user", None)
            if user is None or not user.is_authenticated:
                raise SyncError("Run this script as an authenticated NetBox user.")
            source = RemoteNetBox(data["source_url"], data["source_token"])
            target = LocalNetBox(user)

            ready, skipped = [], []
            for change in compare(source, target):
                if target.can_write(change):
                    ready.append(change)
                else:
                    skipped.append(f"site {change.desired.slug}: missing local {change.permission} permission.")
            output = f"Remote source ({source.endpoint.hostname}) -> this NetBox instance\n\n"
            output += render_plan(ready, skipped)
            self.output = output

            if not commit:
                self.log_info("Preview only. No records were written.")
                return output

            # Each run builds a fresh plan, including the run that saves changes.
            verified, rejected = apply(ready, target)
            for receipt in verified:
                self.log_success(receipt)
            if rejected:
                output += "\n\n" + "\n".join(f"SKIPPED ON APPLY: {reason}" for reason in rejected)
            return output + f"\nResult: {len(verified)} verified, {len(skipped) + len(rejected)} skipped."
        except SyncError as exc:
            raise AbortScript(str(exc)) from None
        except (KeyError, TypeError, ValueError, IntegrityError, ValidationError):
            raise AbortScript("The sync could not validate or save its data. No local records were committed.") from None

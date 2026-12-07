"""Compare active NetBox DNS records with answers from one authoritative server."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from io import StringIO

# NetBox DNS and dnspython must already be installed in both web and worker
# environments. A Git Data Source cannot install these dependencies.
from dns import exception, flags, message, name, query, rcode, rdata, rdataclass, rdatatype
from extras.scripts import IPAddressVar, MultiChoiceVar, ObjectVar, Script, StringVar
from netbox_dns.models import Record, Zone
from utilities.exceptions import AbortScript


TYPES = ("A", "AAAA", "CAA", "CNAME", "MX", "NS", "PTR", "SRV", "TXT")
MAX_QUERIES = 500


def ask(server, owner, rrtype):
    """Send a DNS question directly, with recursion off and TCP fallback."""
    question = message.make_query(owner, rrtype)
    question.flags &= ~flags.RD
    response, _ = query.udp_with_fallback(question, server, timeout=3)
    return response


def owner_values(response, owner, rrtype):
    """Return values only at the queried owner, excluding CNAME target answers."""
    return {
        item.to_digestable(): item.to_text()
        for rrset in response.answer
        if rrset.name == owner and rrset.rdtype == rrtype and rrset.rdclass == rdataclass.IN
        for item in rrset
    }


def assess(response, zone_name, owner, rrtype, expected):
    """Separate proven absence and mismatches from incomplete DNS answers."""
    status = response.rcode()
    if status not in (rcode.NOERROR, rcode.NXDOMAIN):
        return "query_error", {}, rcode.to_text(status)
    if not response.flags & flags.AA:
        return "query_error", {}, "No authoritative answer. Check the server, DNS view or delegation."

    actual = owner_values(response, owner, rrtype)
    if actual:
        if expected.keys() <= actual.keys():
            return "match", actual, ""
        return "missing_values", actual, "Some expected values are missing from the live RRset."
    aliases = owner_values(response, owner, rdatatype.CNAME)
    if aliases:
        return "different_type", {}, "CNAME at owner: " + " | ".join(sorted(aliases.values()))

    # An absent answer without the selected zone's SOA might be a referral or an incomplete response.
    has_zone_soa = any(
        rrset.name == zone_name and rrset.rdtype == rdatatype.SOA and rrset.rdclass == rdataclass.IN
        for rrset in response.authority
    )
    if not has_zone_soa:
        return "query_error", {}, "No authoritative negative answer for the selected zone."
    if status == rcode.NXDOMAIN:
        return "missing_name", {}, "The authoritative server returned NXDOMAIN."
    return "missing_rrset", {}, "The owner exists but has no answer of this type."


def check_rrset(server, zone_name, owner, rrtype, expected):
    """Return an actionable CSV row for a missing record or query error."""
    try:
        response = ask(server, owner, rrtype)
        result, actual, detail = assess(response, zone_name, owner, rrtype, expected)
    except (exception.DNSException, OSError) as exc:
        result, actual, detail = "query_error", {}, type(exc).__name__
    return (
        result, owner.to_text(), rdatatype.to_text(rrtype),
        " | ".join(sorted(expected[key] for key in expected.keys() - actual.keys())),
        " | ".join(sorted(actual.values())), detail,
    )


def csv_cell(text):
    """Keep report cells literal when operators open the CSV in a spreadsheet."""
    value = str(text)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


class ReportDNSZoneGaps(Script):
    """Check whether records expected in one NetBox DNS view are being served."""

    zone = ObjectVar(model=Zone)
    server = IPAddressVar(label="Authoritative DNS server IP")
    record_types = MultiChoiceVar(
        choices=tuple((kind, kind) for kind in TYPES), required=False,
        description="Leave blank to check A, AAAA, CAA, CNAME, MX, NS, PTR, SRV and TXT.",
    )
    owner_suffix = StringVar(
        required=False, description="Optional zone-relative name or absolute suffix for large zones.",
    )

    class Meta:
        name = "Report DNS records missing from an authoritative zone"
        description = "Compare active NetBox DNS records with direct DNS answers and return CSV findings."
        commit_default = False
        scheduling_enabled = False
        job_timeout = 300

    def run(self, data, commit):
        """Check authorized records, with no NetBox or DNS writes in either mode."""
        user = self.request.user
        zone = Zone.objects.restrict(user).filter(pk=data["zone"].pk).first()
        if zone is None:
            raise AbortScript("The selected zone is unavailable to your user.")
        server = str(data["server"])
        zone_name = name.from_text(zone.name).canonicalize()
        try:
            suffix = name.from_text(data["owner_suffix"], origin=zone_name).canonicalize() if data.get("owner_suffix") else zone_name
        except exception.DNSException:
            raise AbortScript("Enter a valid owner suffix within the selected zone.") from None
        if not suffix.is_subdomain(zone_name):
            raise AbortScript("The owner suffix must be inside the selected zone.")

        selected_types = data.get("record_types") or TYPES
        records = Record.objects.restrict(user).filter(
            zone=zone, active=True, type__in=selected_types,
        ).values_list("pk", "fqdn", "name", "type", "value")
        expected = defaultdict(dict)
        for record_id, fqdn, relative, record_type, value in records.iterator():
            try:
                owner = name.from_text(fqdn or relative, origin=zone_name).canonicalize()
                if not owner.is_subdomain(zone_name):
                    raise AbortScript(f"NetBox record #{record_id} is outside the selected zone.")
                if not owner.is_subdomain(suffix):
                    continue
                rrtype = rdatatype.from_text(record_type)
                item = rdata.from_text(rdataclass.IN, rrtype, value, origin=zone_name, relativize=False)
                expected[owner, rrtype][item.to_digestable()] = item.to_text()
            except (exception.DNSException, ValueError):
                raise AbortScript(f"Cannot parse the name or value of NetBox DNS record #{record_id}.") from None
            if len(expected) > MAX_QUERIES:
                raise AbortScript(f"More than {MAX_QUERIES} record sets. Select types or an owner suffix.")

        if not expected:
            self.log_warning("No visible active records matched the selection. No DNS queries were made.")
            return ""

        try:
            soa = ask(server, zone_name, rdatatype.SOA)
        except (exception.DNSException, OSError) as exc:
            raise AbortScript(f"Could not query the selected server for the zone SOA: {type(exc).__name__}.") from None
        if soa.rcode() != rcode.NOERROR or not soa.flags & flags.AA or not owner_values(soa, zone_name, rdatatype.SOA):
            raise AbortScript("Server did not return an authoritative SOA for the selected zone. Check the DNS view.")

        output = StringIO()
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("result", "owner", "type", "expected_missing_or_unverified", "observed", "detail"))
        totals = Counter()

        def check(item):
            (owner, rrtype), values = item
            return check_rrset(server, zone_name, owner, rrtype, values)

        with ThreadPoolExecutor(max_workers=8) as workers:
            for finding in workers.map(check, sorted(expected.items())):
                totals[finding[0]] += 1
                if finding[0] != "match":
                    writer.writerow(csv_cell(value) for value in finding)

        self.log_info(f"Checked {len(expected)} record sets on {server}. Matches: {totals['match']}.")
        for category, count in sorted(totals.items()):
            if category != "match":
                self.log_warning(f"{category}: {count}. See CSV output.")
        return output.getvalue()

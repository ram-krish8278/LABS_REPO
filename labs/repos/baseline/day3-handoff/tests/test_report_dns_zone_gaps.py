"""Verify the DNS report against constructed authoritative DNS responses."""

from io import StringIO
import csv
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from dns import exception, flags, message, name, rcode, rdatatype, rrset


def stub(module_name, **members):
    module = ModuleType(module_name)
    vars(module).update(members)
    return module


class AbortScript(Exception):
    pass


with patch.dict(sys.modules, {
    "extras.scripts": stub("extras.scripts", Script=object, IPAddressVar=Mock(),
                          MultiChoiceVar=Mock(), ObjectVar=Mock(), StringVar=Mock()),
    "netbox_dns.models": stub("netbox_dns.models", Record=Mock(), Zone=Mock()),
    "utilities.exceptions": stub("utilities.exceptions", AbortScript=AbortScript),
}):
    from scripts import report_dns_zone_gaps as report


ZONE = name.from_text("example.test.")
OWNER = name.from_text("app.example.test.")
SERVER = "192.0.2.53"
SOA = rrset.from_text(
    ZONE, 60, "IN", "SOA", "ns.example.test. hostmaster.example.test. 1 60 60 3600 60"
)


def response(owner=OWNER, kind="A", *, authoritative=True, status=rcode.NOERROR):
    reply = message.make_response(message.make_query(owner, kind))
    if authoritative:
        reply.flags |= flags.AA
    reply.set_rcode(status)
    return reply


def addresses(*values):
    return {item.to_digestable(): item.to_text()
            for item in rrset.from_text(OWNER, 60, "IN", "A", *values)}


class DNSReportTests(unittest.TestCase):
    def test_authoritative_nxdomain_and_missing_type_are_distinct(self):
        for status, expected in ((rcode.NXDOMAIN, "missing_name"), (rcode.NOERROR, "missing_rrset")):
            with self.subTest(status=status):
                reply = response(status=status)
                reply.authority.append(SOA)
                self.assertEqual(report.assess(reply, ZONE, OWNER, rdatatype.A, addresses("192.0.2.1"))[0], expected)

    def test_absence_without_valid_authority_is_not_classified_as_missing(self):
        for reply in (response(authoritative=False), response(), response(status=rcode.SERVFAIL)):
            with self.subTest(reply=reply):
                self.assertEqual(
                    report.assess(reply, ZONE, OWNER, rdatatype.A, addresses("192.0.2.1"))[0],
                    "query_error",
                )

    def test_reports_missing_values_in_multi_value_rrset(self):
        reply = response()
        reply.answer.append(rrset.from_text(OWNER, 60, "IN", "A", "192.0.2.1"))
        with patch.object(report, "ask", return_value=reply):
            finding = report.check_rrset(SERVER, ZONE, OWNER, rdatatype.A, addresses("192.0.2.1", "192.0.2.2"))
        self.assertEqual(finding[:5], ("missing_values", OWNER.to_text(), "A", "192.0.2.2", "192.0.2.1"))

    def test_cname_target_answer_does_not_satisfy_an_a_record_at_the_owner(self):
        reply = response()
        reply.answer.extend([
            rrset.from_text(OWNER, 60, "IN", "CNAME", "other.example.test."),
            rrset.from_text("other.example.test.", 60, "IN", "A", "192.0.2.1"),
        ])
        self.assertEqual(report.assess(reply, ZONE, OWNER, rdatatype.A, addresses("192.0.2.1"))[0], "different_type")

    def test_timeout_remains_a_query_error(self):
        with patch.object(report, "ask", side_effect=exception.Timeout):
            finding = report.check_rrset(SERVER, ZONE, OWNER, rdatatype.A, addresses("192.0.2.1"))
        self.assertEqual(finding[0], "query_error")

    def test_wire_query_disables_recursion_and_uses_explicit_server(self):
        with patch.object(report.query, "udp_with_fallback", return_value=(response(), False)) as send:
            report.ask(SERVER, OWNER, rdatatype.A)
        question, server = send.call_args.args
        self.assertFalse(question.flags & flags.RD)
        self.assertEqual(server, SERVER)


class NetBoxReportTests(unittest.TestCase):
    def setUp(self):
        self.script = report.ReportDNSZoneGaps()
        self.script.request = SimpleNamespace(user=object())
        self.script.log_info = Mock()
        self.script.log_warning = Mock()
        self.zone = SimpleNamespace(pk=7, name="example.test")
        self.data = {"zone": self.zone, "server": SERVER}
        report.Zone.objects = MagicMock()
        report.Record.objects = MagicMock()
        report.Zone.objects.restrict.return_value.filter.return_value.first.return_value = self.zone
        self.records = report.Record.objects.restrict.return_value.filter.return_value
        self.records.values_list.return_value.iterator.return_value = [
            (41, "app.example.test.", "app", "A", "192.0.2.1"),
            (42, "app.example.test.", "app", "A", "192.0.2.2"),
        ]

    def test_script_checks_visible_active_records_once_per_owner_and_type(self):
        apex = response(ZONE, "SOA")
        apex.answer.append(SOA)
        missing = response(status=rcode.NXDOMAIN)
        missing.authority.append(SOA)
        with patch.object(report, "ask", side_effect=[apex, missing]) as ask:
            output = self.script.run(self.data, commit=True)
        self.assertEqual(ask.call_count, 2)
        report.Record.objects.restrict.assert_called_once_with(self.script.request.user)
        report.Record.objects.restrict.return_value.filter.assert_called_once_with(
            zone=self.zone, active=True, type__in=report.TYPES,
        )
        rows = list(csv.DictReader(StringIO(output)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["result"], "missing_name")
        self.assertEqual(rows[0]["expected_missing_or_unverified"], "192.0.2.1 | 192.0.2.2")
        self.records.update.assert_not_called()
        self.records.delete.assert_not_called()

    def test_wrong_server_aborts_before_record_queries(self):
        with patch.object(report, "ask", return_value=response(ZONE, "SOA", authoritative=False)) as ask:
            with self.assertRaisesRegex(AbortScript, "authoritative SOA"):
                self.script.run(self.data, commit=False)
        ask.assert_called_once_with(SERVER, ZONE, rdatatype.SOA)

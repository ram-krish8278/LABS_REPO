"""Test the actual NetBox script without a NetBox server or a network call."""
import sys
import unittest
from types import ModuleType
from unittest.mock import Mock, patch

extras = ModuleType("extras")
script_module = ModuleType("extras.scripts")
script_module.Script = type("Script", (), {})
requests = ModuleType("requests")
requests.post = Mock()

# Only NetBox's base class and the HTTP client are replaced.
with patch.dict(sys.modules, {"extras": extras, "extras.scripts": script_module, "requests": requests}):
    from scripts.send_dns_change import SendDNSChange


class SendDNSChangeTests(unittest.TestCase):
    def setUp(self):
        requests.post.reset_mock()
        self.script = SendDNSChange()
        self.script.log_info = Mock()
        self.script.log_success = Mock()
        self.data = {
            "webhook_url": "https://receiver.example.test/inbox",
            "id": 42, "zone": {"name": "mgmt.nexora.example"}, "name": "demo",
            "type": "TXT", "value": '"Hello from pynetbox"', "ttl": 600,
        }

    def test_preview_sends_nothing(self):
        self.script.run(self.data, commit=False)
        requests.post.assert_not_called()

    def test_requires_https(self):
        self.data["webhook_url"] = "http://receiver.example.test/inbox"
        with self.assertRaises(ValueError):
            self.script.run(self.data, commit=True)
        requests.post.assert_not_called()

    def test_sends_expected_record(self):
        self.script.run(self.data, commit=True)
        requests.post.assert_called_once_with(
            self.data["webhook_url"],
            json={"record": {
                "id": 42, "zone": "mgmt.nexora.example", "name": "demo",
                "type": "TXT", "value": '"Hello from pynetbox"', "ttl": 600,
            }},
            timeout=10,
        )
        requests.post.return_value.raise_for_status.assert_called_once()
        self.script.log_success.assert_called_once()

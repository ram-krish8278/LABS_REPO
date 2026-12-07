"""NetBox custom script: send one DNS change to the demonstration destination.

Upload this file in NetBox's Scripts page. It runs INSIDE NetBox, not locally.
One event rule selects created/updated/deleted records and supplies Action data:
    {"webhook_url": "https://webhook.site/YOUR-UNIQUE-ID"}
NetBox supplies the record fields alongside this destination setting.
"""

import requests
from urllib.parse import urlsplit
from extras.scripts import Script


class SendDNSChange(Script):
    """Build a small external-system payload from the event rule's record data."""

    class Meta:
        """Display settings for the NetBox script selector."""
        name = "Send DNS change"
        description = "Send a demo DNS create, update or delete to webhook.site."
        commit_default = True
        scheduling_enabled = False

    def run(self, data, commit):
        """Send the selected record fields; do not change NetBox objects."""
        if not commit:
            self.log_info("No request sent: commit is disabled.")
            return
        webhook_url = data.get("webhook_url", "")
        if not isinstance(webhook_url, str):
            raise ValueError("Set webhook_url in the event rule's Action data.")
        destination = urlsplit(webhook_url)
        if destination.scheme != "https" or not destination.hostname:
            raise ValueError("Set webhook_url in Action data to the current HTTPS receiving URL.")

        # Event rules pass flat record fields plus our webhook_url setting.
        # Use these fields for delete too: that object no longer exists to GET.
        payload = {
            "record": {
                "id": data["id"],
                "zone": data["zone"]["name"],
                "name": data["name"],
                "type": data["type"],
                "value": data["value"],
                "ttl": data["ttl"],
            },
        }
        response = requests.post(webhook_url, json=payload, timeout=10)
        response.raise_for_status()
        self.log_success(f"Delivered DNS record {data['id']} - ttl: {data['ttl']} - name: {data['name']} to the receiver.")

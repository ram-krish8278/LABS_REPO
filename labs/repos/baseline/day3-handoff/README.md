# Govern the Day 3 NetBox script

Yesterday we uploaded SendDNSChange to NetBox. Today you put that same Python file in Git, review a change to it, and let NetBox fetch the reviewed script.

- scripts/send_dns_change.py is the actual Day 3 module.
- tests/test_send_dns_change.py checks the script without a live connection.
- .github/workflows/review.yml runs the tests on every pull request.

## Prepare the Git Data Source

1. Create an empty scripts repository in GitHub. In a copy of this folder, run the following commands with your repository URL. Then invite your reviewer if this is a paired lab. The reviewer checks the change before you merge.

```sh
git init -b master
git remote add origin 'https://github.com/<GITHUB_OWNER>/<SCRIPTS_REPO>.git'
git add .
git commit -m "Start the NetBox scripts lab"
git push -u origin master
```

2. In your assigned NetBox instance, create an enabled **Git Data Source** named **day4-netbox-scripts**, pointing to your assigned scripts repository and branch **master**. Leave automatic sync off for the demo. The Git backend requires dulwich. Use an assigned read-only Git credential for a private repository. Add ignore rules for tests/* and documentation if you want the source to index only runnable files. Sync and find **scripts/send_dns_change.py** in Data Files.
3. For a Data Source dedicated to runnable scripts, add ignore rules for tests/*, README.md and requirements.txt. In the core Scripts UI used on Day 3, add the script module from that Data Source by selecting **scripts/send_dns_change.py**. If the old manual upload conflicts, record its source and Event Rule settings, disable the rule, and replace the old module in the classroom lab before pointing the rule at the connected module. On installations using the NetBox Scripts plugin, connect a Data Source project at **scripts/** and enable the Script File there instead. Keep the receiver and other event settings in NetBox as on Day 3.
4. Leave the outbound rule off during the PR walkthrough.

## Propose and review the Python change

For local checks, create a virtual environment and install the dependencies from this directory. In Bash on Windows, activate with `source .venv/Scripts/activate` instead.

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

    git switch -c dns-delivery-log
    python3 -m unittest discover -s tests -v

In **scripts/send_dns_change.py**, edit the success log to include the record type. Add **type: {data['type']}** in the existing f-string. Then change the success-log assertion in **tests/test_send_dns_change.py** to check for **type: TXT** in the logged message:

    self.assertIn("type: TXT", self.script.log_success.call_args.args[0])

Run the tests, inspect the diff and open a PR to master.

    python3 -m unittest discover -s tests -v
    git diff -- scripts tests
    git add scripts/send_dns_change.py tests/test_send_dns_change.py
    git commit -m "Include record type in the DNS delivery log"
    git push -u origin dns-delivery-log

Expect the three DNS test cases and **OK** in Actions. The tests cover no outbound request in dry-run, rejection of an HTTP URL, and the exact outgoing payload and success log. CI uses no NetBox or receiver credentials. The reviewer checks both diffs and approves the current revision. The requested change should affect the log while preserving the payload.

## Confirm what NetBox is running

After merge, sync the Git Data Source. If the linked script module shows an update pending, sync the module too. Open the script’s Source view and compare the changed line with the merged script. Synchronizing the code does not trigger the DNS Event Rule.

For the behavior check, select the linked script in the existing **day3-script-dns** rule. Enable only that rule and make a controlled TTL change on the training TXT, using the same class receiver as Day 3. Check the resulting Script job for **type: TXT** and match the received ID and TTL to the NetBox record. Disable the rule afterward. If the Day 3 TXT was removed during cleanup, use the Day 3 lab setup to recreate the sample TXT first.

Keep the PR, tests, approval, merged commit, and Script job as evidence. The Terraform lab next uses that same review pattern for data changes.

## Operate on an approved branch

Connect the Git Data Source only to the reviewed branch. Use a repository-scoped read credential and give data-source configuration and script execution rights to the appropriate operators. Review changes to scripts, tests and workflows together. A script revision executes with access to the NetBox process, so treat its deployment as a privileged change. Keep the webhook receiver restricted to approved destinations through the NetBox environment's egress controls.

Run the PR workflow on a disposable GitHub runner. It needs repository read access and no NetBox credentials. The offline suite checks DNS delivery, DNS report results, and the DiffSync script against separate in-memory NetBox APIs. Before promoting a script revision or upgrading NetBox, load it on staging and verify the Script job and receiver payload with the classroom Event Rule.


## Sync sites into this NetBox

Use two assigned lab instances. The remote instance supplies the sites. Run the script from the instance that should receive them.

1. Install the packages in `requirements.txt` in the NetBox web and worker Python environments. In **Scripts**, link **scripts/sync_netbox_sites.py** from the Git Data Source.
2. For a small preview, create **Training Sydney** (`training-sydney`) in both instances, with description **App office** on the remote and **Old app office** locally. Use the same site status on both. Add **Training Perth** (`training-perth`, **Services office**) only to the remote and **Training Local** (`training-local`, **Local lab office**) only to the destination. The records already in your labs can contribute other changes too.
3. Open **Scripts → Sync sites from remote NetBox** in the destination. Enter the remote HTTPS URL and a short-lived API token with view access to sites. Leave **Commit** unchecked and run the job.
4. In **Output**, look for `UPDATE site training-sydney` and `CREATE site training-perth`. The local-only site stays in place. The job compares every site the remote token can read. Check the full plan before deciding whether to apply it.

### How the comparison works

Start at `SyncNetBoxSites.run()`. `RemoteNetBox` reads site pages with pynetbox, and `LocalNetBox` reads visible sites through the NetBox ORM. Both load the same `SiteRecord` model into a `SiteSnapshot` adapter. Think of an adapter as one instance's list of sites.

NetBox gives each site a unique slug. Remote site ID 842 and local site ID 17 can both have the slug `training-sydney`. DiffSync uses that shared slug to compare name, description, and status. Site tenant, region, group, tags, addresses, and other fields are outside the demo's write fields. On a new site, those fields take their normal NetBox defaults.

### Confirm the result

For an apply in your assigned lab, the user running the job needs local **View**, **Add**, and **Change** permissions for **DCIM → Sites**, as appropriate to the previewed changes. Rerun with **Commit** enabled after reviewing the full plan. The job recalculates the diff and applies eligible creates and updates.

The success log gives the verified local site IDs. Open the sites in **Organization → Sites** and check the saved name, description, and status. Run a fresh preview to find any remaining differences. A missing permission or pre-save model rejection skips that site, and a database write failure or readback mismatch rolls back the sync.

## Report missing records in a DNS zone

**scripts/report_dns_zone_gaps.py** is another read-only NetBox Custom Script. Link it from the same Git Data Source. It uses dnspython, the library already used by NetBox DNS. The worker needs UDP and TCP port 53 access to the assigned authoritative server.

1. Open **Report DNS records missing from an authoritative zone**. Select the NetBox DNS zone in the intended view and enter the authoritative server IP that serves that view from the worker.
2. Leave **Commit** off. By default the report checks A, AAAA, CAA, CNAME, MX, NS, PTR, SRV and TXT records. On larger zones, select types or enter an owner suffix to narrow the run. Each run covers up to 500 record sets.
3. Review the finding counts in the job log and copy the findings CSV from Output. The report uses direct, non-recursive DNS queries and requires an authoritative SOA from the selected zone first.

| Finding | Meaning |
| --- | --- |
| missing_name | The expected owner returned authoritative NXDOMAIN. |
| missing_rrset | The owner exists, but the authoritative server has no records of the expected type. |
| missing_values | The type exists, but one or more expected values are missing. |
| different_type | A CNAME was returned at the owner instead of the expected type. |
| query_error | The answer was inconclusive, such as a timeout, SERVFAIL, refusal, or referral. |

For an individual finding, reproduce the question with **dig @SERVER OWNER TYPE +norecurse**. The job compares visible active NetBox records against one server's view. It does not enumerate live-only names, compare TTLs, or modify NetBox or DNS.

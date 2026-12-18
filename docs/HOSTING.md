# Stage 7C — Hosting decision

Reviewed 18 December 2026 for a ₹0 incremental hosting budget. No account
was created, no payment details were entered and no cloud resources were
provisioned. Plan terms and regional inventory can change.

**Use the local demo for 7D unless an independent host is approved.** An
existing always-on Linux machine is the simplest independent option if the
owner already has one. Oracle Cloud A1 is the strongest free cloud candidate
for a trial. Its idle reclamation policy makes it a poor place to promise
uninterrupted monitoring. No independent host or free allocation is verified.

## What has to stay running

The [production stack](../compose.production.yaml) has five long-running
services before enabling email delivery. The API, worker and PostgreSQL
must stay available without browser visits. Caddy terminates HTTPS. The
backup service writes a fresh dump at startup and daily. Email delivery
adds a sixth service and needs a working SMTP route. Telegram is optional.
Hosting just the frontend would leave checks dependent on another machine.

[Stage 7A measurements](RELEASE_CHECKS.md) recorded 87.5 MiB for the API,
94.5 MiB for the worker and 64.87 MiB for PostgreSQL at idle. These samples
exclude production peaks, the OS, builds, email delivery and backups. Two
concurrent [password hashes](../backend/app/security/passwords.py) can
request another 128 MiB. Start the experiment with 1 Arm OCPU, 4 GB RAM
and a 50 GB boot disk. Measure peak usage and free space during the soak
test before resizing.

At 20 distinct URLs checked every 15 minutes, a 31-day month has 59,520
scheduled checks before retries. At an illustrative 10 KiB of normalized
data per observation that is about 581 MiB per month before indexes,
events, logs and backup copies. Identical URLs can share a fetch. Daily
full dumps accumulate, so measure actual dump growth and set retention
before leaving this stack unattended.

### Arm compatibility check

The Python, Node, Caddy and PostgreSQL base image manifests all listed
Linux Arm64. Both production Dockerfiles built locally with Buildx using
`--platform linux/arm64 --load`. This verifies the image builds only.
Runtime behavior and performance on a real A1 host remain untested.

## Options

| Option | Limits and billing | Decision |
|---|---|---|
| Existing separate Linux host | No new hosting subscription if already owned. Power, connectivity, storage and any domain still need coverage. | Preferred if available and approved. Test recovery after power loss and confirm access while the development laptop is off. |
| [OCI Always Free A1](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) | 1,500 OCPU-hours and 9,000 GB-hours monthly across A1 instances. Combined boot and block storage allowance of 200 GB and five volume backups in the home region. | Fits the proposed VM on paper. Availability, identity verification and reclamation remain open risks. |
| [Google Cloud Compute Engine](https://docs.cloud.google.com/free/docs/free-cloud-features) | Requires a billing account. One e2-micro equivalent across three eligible US regions, 30 GB-months of standard disk and 1 GB of eligible outbound transfer. [Public IPv4 pricing](https://cloud.google.com/vpc/network-pricing#ipaddress) gives one free hour per month and charges USD 0.005 per hour thereafter. | For a 31-day month, one continuously attached standard external IPv4 address alone costs about USD 3.72 before taxes or credits. Reject this configuration for ₹0. |
| [Render Free](https://render.com/docs/free) | 750 instance-hours per workspace per month. Web services sleep after 15 minutes without inbound traffic. No persistent web disk. Free PostgreSQL expires after 30 days. SMTP ports 25, 465 and 587 are blocked. | Unsuitable for the polling loop, durable data and email-first delivery. |
| [Railway Free](https://docs.railway.com/pricing/free-plan) | No card required. USD 5 monthly usage, three services, 0.5 GB RAM each and a single 0.5 GB volume. Outbound activity can keep polling services awake and consuming credit. Services stop when credit runs out. | The current stack exceeds the service count. Storage and credit limits also make continuous operation uncertain. |
| Development laptop | Existing Docker environment and local storage. Closing the browser is fine. Sleep, shutdown and network loss interrupt monitoring. | Ready for a local demo. No device-off claim. |

## Oracle preflight and spending controls

1. Confirm eligibility with the owner before signup. [Oracle India’s FAQ](https://www.oracle.com/in/cloud/free/faq/)
   describes the one-account limit, card verification, possible temporary
   authorization holds and lack of a Free Tier SLA. Account acceptance is
   unknown. Do not create duplicate accounts or enter payment details.
2. If India is the desired location, check [Mumbai or Hyderabad](https://docs.oracle.com/en-us/iaas/Content/General/Concepts/regions.htm)
   during signup. Neither region listing guarantees a free VM slot. Select
   an eligible home region before provisioning. If capacity is unavailable,
   wait or use the local demo.
3. In a 744-hour month the suggested VM uses 744 OCPU-hours and 2,976
   GB-hours. Subtract existing tenancy usage first. Verify A1, Linux image,
   boot volume, public address, backups and networking in the cost estimate.
   [Oracle network pricing](https://www.oracle.com/cloud/price-list/) lists
   the first 10 TB of monthly outbound transfer from APAC as free. Check the
   actual traffic category and remaining allowance. Avoid paid images, load
   balancers, managed databases and trial-only resources.
4. Keep the account on the free plan. Exclude temporary credits from the
   monthly estimate. [OCI budgets](https://docs.oracle.com/en-us/iaas/Content/Billing/Concepts/budgetsoverview.htm)
   are soft alerts evaluated about daily. They cannot enforce a zero bill.
   Stop if any charge is shown or unclear. Recheck DNS, SMTP, external
   backup storage and shopping API costs separately. Leave optional provider
   credentials unset until approved.
5. [Idle reclamation](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
   can apply over seven days when CPU at the 95th percentile, network use
   and A1 memory use are all below 20%. A lightly used Watchdog instance
   could meet these criteria. Keep encrypted off-host backups and an
   independent check for missed polls. A 24-hour trial cannot rule out
   seven-day reclamation.

## Deployment gate

Before an independent deployment, confirm the host, a zero-cost estimate,
administrator access, a hostname with DNS control, outbound HTTPS and SMTP
availability, and protected off-host backup space. Follow the
[recovery guide](PRODUCTION.md). For 7E, record scheduled and completed
checks, failures, restarts, disk growth and alert delivery during 24 hours.
Test with the laptop off only when the services actually run elsewhere.

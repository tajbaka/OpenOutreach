# Database Mac: next network restriction stage

The owner wants every current/future device enrolled in the Boundera tailnet to
be able to reach PostgreSQL with valid database credentials. Preserve local Mac
administration. Direct SQL access outside Tailscale and localhost should be
blocked. Windows SSH remains unnecessary and unauthorized.

Windows/Vercel prerequisites are complete as of 2026-12-01 06:24 UTC:

- OpenOutreach and Status Checker production deployments use the scoped public
  HTTPS gateway. Their shared SQL credentials were removed. Status retains its
  own separate Neon database. Health, scoped authentication, heartbeat timestamp
  preservation and retired-route checks passed. No real outreach test action
  was queued.
- The saved Tailscale grant permits `autogroup:member` and `autogroup:tagged` to
  `100.122.253.85` and `fd7a:115c:a1e0::912d:fd56` on TCP 5432 only. Policy tests
  passed; SSH rules and Mac-only Funnel permission were preserved.
- Windows authenticated read-only SQL connections worked over both Tailscale
  addresses, and an incorrect password was rejected.
- The owner authorized the Windows supervisor restart. Its actual Gmail and
  enrichment workers now connect to `100.122.253.85`; the old `192.168.18.3`
  connections are gone. It runs unchanged `cd9d153` source in email-only mode,
  with code updates, installs and migrations disabled. Its fresh heartbeat is
  visible through production Status Checker. No task/campaign/control mutation
  was made by the restart helper.

Continue locally on the database Mac:

1. Read the live configuration and establish local-console rollback before any
   networking change. Preserve the gateway's running `9327947...+sequence-fix.1`
   release/configuration. Do not reinstall it, replace its approved fix, recreate
   roles/keys, pull sender source, run migrations or restart sender supervisors.
2. Inspect the actual PostgreSQL/container/VM listener, published ports, host
   firewall and any router forwarding. Windows's successful Tailscale SQL session
   was seen by PostgreSQL as server `172.18.0.2/32`, client `172.18.0.1/32`.
   Determine where NAT occurs. Do not blindly put only Tailscale client CIDRs in
   `pg_hba.conf`: the database may not see those addresses. Enforce the ingress
   restriction where Tailscale and LAN/public traffic can be distinguished.
3. Verify every remaining consumer's permitted route, including MacBook Air's
   sender, local Social Studio, local gateway roles, local administration and
   required maintenance jobs. Windows's running clients are already migrated.
   If another running client still uses LAN, coordinate its safe transition
   before blocking that route. Do not stop it mid-send or retry uncertain work.
4. Apply only the necessary reversible host/container/firewall/database access
   changes to preserve localhost and tailnet SQL while closing non-tailnet
   ingress. Keep database authentication. Preserve the public authenticated
   HTTPS gateway on its existing Funnel port; never Funnel PostgreSQL or SSH.
   If a database/container restart would be required, prepare that exact change
   and identify its client impact before interrupting services.
5. Verify permitted local and Tailscale reads and rejected non-tailnet paths.
   Keep network/SQL tests read-only; never create a campaign, email, post, repost
   or other real action as a test. Report concrete tested paths, failures and
   rollback details. Request the final Windows/Vercel retest before declaring
   the whole restriction complete.

Old Vercel deployments still retain historical credentials behind deployment
protection. Retire them only after the restricted routes and consumers pass.
Coordinate any shared-credential rotation across every consumer; environment
variable deletion alone was not revocation. The Social Studio cloud-approval
trust issue and source merges into main are separate outstanding work.

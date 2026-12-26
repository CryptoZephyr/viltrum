# Runbook

What to do when something is wrong. Symptoms are quoted from real failures.

## Before a run

```bash
vx node list                     # three nodes alive
vx disk list | wc -l             # the pool is not full
vx point list                    # no frozen disks from an old test
```

A full disk pool is the single most common cause of "nothing works": a machine with no room
sits at `stopped -> running` and never writes a log. Clear in the order points, machines,
disks, because a point holds its disks frozen.

## The proxy is up but nothing reaches the vendor

Check the host's forward rules first, not the proxy.

```bash
sudo iptables -S FORWARD | head -1          # -P FORWARD DROP means trouble
sudo iptables -S DOCKER-USER | grep 10.64   # the two accept rules should be here
```

If they are missing, add them and persist them:

```bash
sudo iptables -I DOCKER-USER -s 10.64.0.0/10 -j ACCEPT
sudo iptables -I DOCKER-USER -d 10.64.0.0/10 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
sudo netfilter-persistent save
```

Never add a masquerade rule for the machine range. It makes egress work and breaks the wall
at the same time, because virtax translates only the machines it gave egress to.

## The agent's calls fail with 429 and the ledger says refused

That is the cap working. Read `/state` on the proxy's loopback to see how much is left, or
raise `--cap`.

## The agent's calls fail with 502 and the ledger says upstream_error

The vendor refused the proxy, usually a 429 from capacity or a bad key. The line carries the
error text and nothing is spent. Retry, or check the key file.

## A machine will not start

```bash
vx machine get <id>      # read the phase path, not the word
vx disk list | wc -l     # pool full?
```

If the error is `a machine has the disk as a block`, the previous machine still holds it:
remove that machine, then create. If it is `the devices do not line up with the point`, add
`--net eth0=<net>` when creating from a point.

## The logs are empty

A stopped machine's log cannot be read. Keep the script alive with a `sleep` and read while
it runs, or capture the output into the ledger path instead.

## Rotating the vendor key

The key lives in the proxy's environment, in the machine, for the length of the run. To
rotate: stop the run, edit the key file, start a new run. Nothing on the ledger disk needs
to change, and the bill continues because the dollars are seeded from the disk.

## Shutting down

```bash
python3 -c 'import harness; harness.Rig().clean()'
```

That removes points, then machines, then disks, and keeps the ledger disk named `wbill`.
Delete that disk by name when you want the bill gone.

## Reading the bill after everything is gone

See `LEDGER.md`, "Reading it without the machine".

## What to attach to a bug report

The request, the cap, the ledger lines around the failure, and `vx machine logs` for the
proxy while it is still running. A cheat that reproduces on a stock single node is a bug in
this project.

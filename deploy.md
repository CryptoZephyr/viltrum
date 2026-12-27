# Deploy

From a bare Linux server to a running supervisor. About twenty minutes, most of
it waiting for virtax to come up.

Every step here has been run on a fresh boxd machine (Ubuntu 24.04, kernel
6.18.0-boxd6, 16 vCPU, 32 GiB) and on a nested VM inside one. Where a step has a
known trap, it is written down next to it.

## What the host needs

- Ubuntu 24.04 or Debian 12, x86-64.
- `/dev/kvm` and nested virtualisation. Check before anything else:
  ```console
  $ ls -l /dev/kvm && cat /sys/module/kvm_intel/parameters/nested
  crw-rw---- 1 root kvm 10, 232 ... /dev/kvm
  Y
  ```
  If `/dev/kvm` is missing, stop: nothing below works without it.
- Kernel 6.17 or later. `uname -r`.
- Passwordless sudo for the user running this.
- 8 GiB of RAM and 40 GiB of disk at the low end. A 16 vCPU / 32 GiB host runs
  the full test suite comfortably; 2 vCPU / 8 GiB runs the product but not the
  suite.
- Outbound internet, for the virtax images and your model vendor.

## 1. Kernel headers and the installer

The virtax host module builds against the running kernel, so its headers must be
installed first.

```console
$ sudo apt-get update
$ sudo apt-get install -y --no-install-recommends "linux-headers-$(uname -r)"
$ mkdir -p ~/virtax && cd ~/virtax
$ curl -fsSL https://storage.googleapis.com/virtax-releases/install-virtax-install.sh | sh
```

If `apt-get` cannot find the headers for your kernel, your distro's kernel has no
matching package: boot a kernel that has one, or build the module from source
with the virtax source tree.

## 2. The cluster

```console
$ cd ~/virtax
$ ./virtax-install init --example single-node
$ cat cluster.toml
```

Three values in `cluster.toml` must name this host: the `ssh` line (user@host),
the `at` line, and the ingress `addresses`. For a host at 10.35.149.201 with the
user `boxd`:

```toml
ssh = "boxd@10.35.149.201"
at  = "10.35.149.201"
addresses = ["10.35.149.201"]
```

SSH must work from the host to itself, with passwordless sudo:

```console
$ ssh -o BatchMode=yes boxd@10.35.149.201 'sudo -n true && echo ok'
ok
```

On some images the SSH service is masked. Unmask it before this step, or the
installer's first look at the host fails:

```console
$ sudo systemctl unmask ssh.socket ssh.service
$ sudo systemctl enable --now ssh.service
```

Then:

```console
$ ./virtax-install up cluster.toml
```

**Known trap (issue 2200).** On some hosts the first `up` refuses the ingress
address with a message about the address being in none of the ranges, and sends
you to give a node an address of its own. That is a false judgement about a
single-node file. Run the same command a second time and it succeeds. The fix is
in a release after 0.1.21.

You are up when the control API answers on port 7400 and three nodes report
alive. The operator key is written to `~/.virtax-state/api-key` for a single-node
install:

```console
$ export PATH=$HOME/.local/bin:$PATH
$ curl -fsSL https://storage.googleapis.com/virtax-releases/install-vx.sh | sh
$ export VIRTAX_API=10.35.149.201
$ export VIRTAX_API_KEY=$(cat ~/.virtax-state/api-key)
$ vx whoami && vx node list
```

## 3. Let machines reach the internet (issue 2369)

This step is not optional and it is not obvious. virtax sends a machine's traffic
out through the host's own routing, so if the host's `FORWARD` policy is `DROP`
(which Docker sets), every machine with `egress all` is cut off. On virtax 0.1.21
and 0.1.22 that happens silently: no error, no log, just timeouts from inside the
machine. From 0.1.23 the worker says so in its log when the host's own rules drop
what machines send out, and it still does not touch your firewall, so the rules
below remain the fix. The proxy machine needs egress, so this must be right before
anything else runs.

```console
$ sudo iptables -S FORWARD | head -1
-P FORWARD DROP
```

If that says `DROP`, add the two rules Docker keeps, so a Docker restart does not
remove them:

```console
$ sudo iptables -I DOCKER-USER -s 10.64.0.0/10 -j ACCEPT
$ sudo iptables -I DOCKER-USER -d 10.64.0.0/10 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
$ sudo apt-get install -y iptables-persistent
$ sudo netfilter-persistent save
```

`10.64.0.0/10` is virtax's default machine network. If you changed `addresses` in
`cluster.toml`, use your range.

Do **not** add a masquerade rule for that range. virtax translates a machine's
traffic itself, and only for machines that were given egress; that is what
enforces `egress none`. A blanket `iptables -t nat -A POSTROUTING -s 10.64.0.0/10
-j MASQUERADE` will make egress work and quietly break the wall, so a machine
with `egress none` reaches the internet too. The accept rules above are the whole
fix.

Prove it works before going further. Create one machine with egress and ask it to
reach the internet:

```console
$ NET=$(vx network list | awk '/^net_/{print $1}' | head -1)
$ D=$(vx disk from-image docker.io/library/alpine:3.20 --name egress-check --json | grep -oE 'dsk_[a-f0-9]+' | head -1)
$ sleep 20
$ M=$(vx machine create $D --kind oci --cpus 1 --memory 256M --net eth0=$NET \
      --egress eth0=all --name egress --command /bin/sh -- \
      -c 'wget -T6 -q -O /dev/null http://1.1.1.1/; echo RC=$?; sleep 20' | grep -oE 'mch_[a-f0-9]+' | head -1)
$ sleep 8 && vx machine logs $M
RC=0
```

`RC=0` means the rules are in place. Anything else means they are not, and the
rest of this guide will look broken for reasons that have nothing to do with
Viltrum.

## 4. Run the supervisor

```console
$ git clone https://github.com/CryptoZephyr/viltrum && cd viltrum
$ cat > upstream.env <<'EOF'
UPSTREAM=https://inference.dahl.global
MODEL=MiniMaxAI/MiniMax-M2.7
API_KEY=<your vendor key>
EOF
$ chmod 600 upstream.env
$ export VIRTAX_API=10.35.149.201 VIRTAX_API_KEY=$(cat ~/.virtax-state/api-key)
$ python3 viltrum.py --cap 500 --api-key-file ./upstream.env
```

`viltrum.py` creates a network, a 1 GiB data disk for the ledger, a proxy
machine, and an agent machine with `egress none`. It prints the proxy address and
the agent's IP. The agent's base URL is the proxy: `http://<proxy-ip>:8080/v1`.

The vendor key never enters the agent's machine; it is passed to the proxy only.

## 5. Check it yourself

The wall, from inside the agent's machine:

```console
$ vx machine exec $AGENT -- sh -c 'wget -T5 -q -O /dev/null https://api.openai.com; echo RC=$?'
RC=1
```

The meter, from the proxy machine's own loopback:

```console
$ vx machine exec $PROXY -- wget -q -O- http://127.0.0.1:8080/state
{"calls":1,"allowed":1,"refused":0,"spent":84,"cap":400,...}
```

The bill, on the disk, after the proxy machine is gone:

```console
$ vx disk copy <ledger-disk> --name bill && sleep 20
$ vx machine create <new-disk> ... --command /bin/sh -- -c 'cat /mnt/ledger.jsonl'
```

## The tests

```console
$ python3 selftest.py    # the rig: 9 checks
$ python3 test_all.py    # the guarantees: 20 checks
```

They need the same cluster and no vendor key; a local stub answers in the
model's shape.

## Traps worth knowing

| Symptom | Cause | What to do |
| --- | --- | --- |
| Every machine hangs at start, no logs | disk pool full. Points freeze disks | remove points first, then machines, then disks. `harness.py clean` does this in order |
| `error: the devices do not line up with the point the machine is to start from` | a machine made from a point was not given the same network devices | add `--net eth0=$NET` |
| `error: a machine has the disk as a block` | the previous machine still holds the disk | remove the machine, then create |
| logs are empty and the machine is `stopped` | a stopped machine's log cannot be read | keep the script alive with a `sleep`, read while it runs |
| `HTTP Error 429: Too Many Requests` from the vendor | the vendor is at capacity | the proxy records it as a ledger line with nothing spent; retry |
| `wget` inside a machine times out with `egress all` | step 3 was skipped | add the two DOCKER-USER rules |

## Licence

Apache-2.0.

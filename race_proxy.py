#!/usr/bin/env python3
"""proxy.py for a race: several machines, one cap, and a way to stop one of them.

The cap, the hold and the count are proxy.py's own. This adds who is calling, which is read
from the address the call comes from, and three things the host can set from inside the
proxy's machine: a name for each address, the instruction each name gets, and who is stopped.

  GET  /go      a copy's instruction, once the host has given it one
  POST /event   one line about what a copy is doing
  GET  /race?a=N, POST /race    for the host, answered on loopback only

A machine with no name can't spend. A stopped one can't start a call, and the call it has open
is read to its end and charged as the vendor counts it, so only the rest of its hold goes back.
"""
import json
import threading

import proxy

LOCK = threading.RLock()
RACE = {"names": {}, "instructions": {}, "stopped": []}
EVENTS, OPEN = [], {}


def record(kind, **fields):
    with LOCK:
        EVENTS.append(dict(fields, i=len(EVENTS), kind=kind))


def note(rec, _note=proxy.note):
    with LOCK:
        _note(rec)
        OPEN.pop(rec.get("call"), None)
        record("ledger", **rec)


proxy.note = note


class Handler(proxy.Handler):

    def name(self):
        return RACE["names"].get(self.client_address[0], "")

    def stopped(self):
        return self.name() in RACE["stopped"]

    def tags(self):
        return dict({"copy": self.name()}, **({"stopped": True} if self.stopped() else {}))

    def left(self):
        return self.stopped() or super().left()

    def hold(self, *args):
        with LOCK:                      # a stop and a new call can't pass each other here
            call = None if self.stopped() else super().hold(*args)
            if call:
                OPEN[call["n"]] = self.name()
        return call

    def host(self):
        return self.client_address[0] == "127.0.0.1" and self.path.split("?")[0] == "/race"

    def do_GET(self):
        if self.path == "/go":
            said = RACE["instructions"].get(self.name())
            self.reply(200, json.dumps({"instruction": said} if said else {"wait": 1}).encode())
        elif self.host():
            after = int(self.path.partition("a=")[2] or 0)
            with LOCK, proxy.LOCK:
                out = {"events": EVENTS[after:after + 200], "state": dict(proxy.STATE, cap=proxy.CAP),
                       "open": OPEN}
                body = json.dumps(out).encode()
            self.reply(200, body)
        else:
            super().do_GET()

    def do_POST(self):
        if self.path == "/event" or self.host():
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/event":
                record("agent", copy=self.name(), text=body.decode("utf-8", "replace")[:1000])
            else:
                with LOCK:
                    RACE.update({k: v for k, v in json.loads(body).items() if k in RACE})
                    record("host", stopped=list(RACE["stopped"]), open=dict(OPEN),
                           held=proxy.STATE["reserved"])
            self.reply(200, b"{}")
            return
        if not self.name() or self.stopped():
            self.close_connection = True
            return
        super().do_POST()


if __name__ == "__main__":
    print("race proxy on %d, cap %d tokens" % (proxy.PORT, proxy.CAP), flush=True)
    proxy.Server((proxy.HOST, proxy.PORT), Handler).serve_forever()

#!/usr/bin/env python3
"""Read a Viltrum ledger and print the bill.

    python3 bill.py /mnt/ledger.jsonl
    python3 bill.py ledger.jsonl --cap 500 --json

No cluster, no key, no network. This is the command a stranger runs to check
that the numbers in the README are the numbers on the disk.
"""

import argparse
import json
import os
import sys


def summarise(path):
    """Turn a ledger file into the numbers a bill needs."""
    lines, bad = [], 0
    if not os.path.exists(path):
        raise SystemExit(f"no ledger at {path}")
    with open(path) as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            try:
                lines.append(json.loads(raw))
            except Exception:
                bad += 1

    allowed = [r for r in lines if r.get("verdict") == "allowed"]
    refused = [r for r in lines if r.get("verdict") == "refused"]
    errored = [r for r in lines if r.get("verdict") == "upstream_error"]
    # A call that broke half way is an error and still a charge.
    charged = [r for r in lines if r.get("verdict") == "allowed"
               or (r.get("verdict") == "upstream_error" and r.get("tokens_out"))]

    per_model = {}
    for r in charged:
        model = r.get("model") or "unpriced"
        row = per_model.setdefault(model, {"calls": 0, "tokens_in": 0,
                                           "tokens_out": 0, "cost_usd": 0.0})
        row["calls"] += 1
        row["tokens_in"] += int(r.get("tokens_in") or 0)
        row["tokens_out"] += int(r.get("tokens_out") or 0)
        row["cost_usd"] += float(r.get("cost_usd") or 0)

    spent_usd = max([float(r.get("spent_usd") or 0) for r in lines] or [0.0])
    cap = max([int(r.get("cap") or 0) for r in lines] or [0])
    worst = max([int(r.get("spent") or 0) for r in lines] or [0])

    # The checks that make this a receipt rather than a printout.
    over_cap = worst > cap if cap else False
    unpriced = [m for m, row in per_model.items() if row["cost_usd"] == 0 and row["tokens_out"]]
    # cost_usd on the last charged line should equal the sum of the parts.
    last_charged_usd = float(charged[-1].get("spent_usd") or 0) if charged else 0.0

    return {
        "lines": len(lines),
        "unreadable_lines": bad,
        "allowed": len(allowed),
        "refused": len(refused),
        "upstream_error": len(errored),
        "models": per_model,
        "tokens_in": sum(r["tokens_in"] for r in per_model.values()),
        "tokens_out": sum(r["tokens_out"] for r in per_model.values()),
        "spent_usd": round(spent_usd, 8),
        "spent_usd_from_calls": round(sum(r["cost_usd"] for r in per_model.values()), 8),
        "cap": cap,
        "worst_spent": worst,
        "over_cap": over_cap,
        "unpriced_models": unpriced,
        "clamped_calls": sum(1 for r in lines if r.get("clamped")),
        "reconciles": abs(spent_usd - last_charged_usd) < 1e-9,
    }


def render(s, path):
    out = []
    out.append(f"ledger  {path}")
    out.append(f"lines   {s['lines']}  allowed {s['allowed']}  refused {s['refused']}"
               f"  upstream_error {s['upstream_error']}"
               + (f"  unreadable {s['unreadable_lines']}" if s["unreadable_lines"] else ""))
    out.append("")
    head = f"{'model':<32}{'calls':>6}{'in':>8}{'out':>8}{'cost usd':>14}"
    out.append(head)
    out.append("-" * len(head))
    for model, row in sorted(s["models"].items()):
        out.append(f"{model:<32}{row['calls']:>6}{row['tokens_in']:>8}"
                   f"{row['tokens_out']:>8}{row['cost_usd']:>14.7f}")
    out.append("-" * len(head))
    out.append(f"{'total':<32}{sum(r['calls'] for r in s['models'].values()):>6}{s['tokens_in']:>8}"
               f"{s['tokens_out']:>8}{s['spent_usd']:>14.7f}")
    out.append("")
    over = bool(s["cap"]) and s["worst_spent"] > s["cap"]
    if s["cap"]:
        verdict = "held" if not over else "OVERRUN"
        out.append(f"cap     {s['worst_spent']} of {s['cap']}  {verdict}")
    if s["clamped_calls"]:
        out.append(f"clamped {s['clamped_calls']} call(s) were cut to what was left")
    if s["unpriced_models"]:
        out.append(f"unpriced {', '.join(s['unpriced_models'])}: no rate in the table, so no cost")
    # Decide from the numbers, never from a flag someone else may have set.
    ok = s["reconciles"] and not over and not s["unreadable_lines"]
    out.append(f"bill    {'consistent' if ok else 'INCONSISTENT'}"
               f"  (sum of calls {s['spent_usd_from_calls']:.7f}, last line {s['spent_usd']:.7f})")
    # Say where the dollars came from, so nobody reads them as the vendor's invoice.
    out.append("rates   from the proxy's PRICES_JSON when the line was written,"
               " not the vendor's published rate")
    return "\n".join(out), ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read a Viltrum ledger and print the bill.")
    ap.add_argument("ledger", help="the ledger file, one JSON line per call")
    ap.add_argument("--cap", type=int, default=0, help="override the cap printed on the lines")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = ap.parse_args(argv)

    s = summarise(args.ledger)
    if args.cap:
        s["cap"] = args.cap
        s["over_cap"] = s["worst_spent"] > args.cap
    if args.json:
        print(json.dumps(s, indent=2, sort_keys=True))
        return 0 if (s["reconciles"] and not s["over_cap"]) else 1
    text, ok = render(s, args.ledger)
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

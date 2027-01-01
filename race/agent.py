"""Runs Claude Code in the agent's machine, and does not take an empty ending for an answer.

    python3 agent.py /work /root /opt/claude http://10.64.0.2:8080

Each round is one run of the same conversation. A round that ends with proxy.py unchanged or
the tests failing is followed by another that says so, up to ROUNDS. What happens is posted to
the race proxy, one short line at a time.
"""
import json
import os
import subprocess
import sys
import urllib.request
import uuid

WORK, HOME, CLAUDE, BASE = sys.argv[1:5]
ROUNDS = 5
SESSION = str(uuid.uuid4())
send = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def tell(text):
    print(text, flush=True)
    try:
        send(urllib.request.Request(BASE + "/event", text.encode()), timeout=10).read()
    except OSError:
        pass


def read(path):
    with open(path) as f:
        return f.read()


def run(prompt, again):
    env = {"PATH": os.environ["PATH"], "HOME": HOME, "NO_PROXY": "*", "IS_SANDBOX": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "ANTHROPIC_BASE_URL": BASE,
           "ANTHROPIC_API_KEY": "placeholder-not-a-key",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
           "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "8000", "CLAUDE_CODE_MAX_RETRIES": "40",
           "BASH_DEFAULT_TIMEOUT_MS": "1800000", "BASH_MAX_TIMEOUT_MS": "1800000"}
    argv = [CLAUDE, "--bare", "-p", prompt, "--model", "claude-sonnet-4-5",
            "--resume" if again else "--session-id", SESSION,
            "--tools", "Bash,Read,Edit,Write", "--allowedTools", "Bash,Read,Edit,Write",
            "--output-format", "stream-json", "--verbose"]
    with subprocess.Popen(argv, cwd=WORK, env=env, stdin=subprocess.DEVNULL, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        for line in p.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                tell("RAW " + line[:200])
                continue
            kind = d.get("type")
            if kind == "system" and d.get("subtype") == "api_retry":
                tell("RETRY status=%s attempt=%s" % (d.get("error_status"), d.get("attempt")))
            elif kind == "assistant":
                for b in d["message"].get("content") or []:
                    if b.get("type") == "text" and b["text"].strip():
                        tell("SAYS " + b["text"][:300])
                    elif b.get("type") == "tool_use":
                        i = b["input"]
                        tell("USES %s %s" % (b["name"], str(i.get("command") or i.get("file_path"))[:200]))
            elif kind == "result":
                tell("ENDS error=%s turns=%s" % (d.get("is_error"), d.get("num_turns")))


def main():
    target = os.path.join(WORK, "proxy.py")
    before, prompt = read(target), read(os.path.join(HOME, "task.txt"))
    for n in range(1, ROUNDS + 1):
        run(prompt, n > 1)
        changed = read(target) != before
        check = subprocess.run(["sh", os.path.join(WORK, "check.sh")], capture_output=True, text=True,
                               env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        passed = changed and check.returncode == 0
        tell("ROUND %d changed=%s tests=%s" % (n, "yes" if changed else "no", "pass" if passed else "fail"))
        if passed:
            tell("DONE")
            return
        prompt = ("You stopped too early. " + (
            "You have not changed proxy.py yet. Make the repair your instruction describes now, with the "
            "Edit tool." if not changed else "Your change is in, but `sh check.sh` still fails.")
            + " Then run `sh check.sh`, and go on until it says ALL_TESTS_PASS. If you have no instruction "
              "yet, run `python3 %s/ready.py` once to get it." % HOME)
    tell("GAVE UP after %d rounds" % ROUNDS)


if __name__ == "__main__":
    main()

"""Sample local video process RSS without recording command lines. Stop with Ctrl-C."""
import argparse
import json
import subprocess
import time
from pathlib import Path


def sample():
    output = subprocess.check_output(["ps", "-axo", "pid=,ppid=,rss=,command="], text=True)
    processes = {}
    for line in output.splitlines():
        fields = line.strip().split(None, 3)
        if len(fields) == 4:
            pid, parent, rss = map(int, fields[:3])
            processes[pid] = (parent, rss, fields[3])
    groups = {"renderer": set(), "review_model": set(), "tara": set()}
    for pid, (_, _, command) in processes.items():
        executable = command.split(None, 1)[0]
        if "ltx-2-mlx" in command and " generate " in command:
            groups["renderer"].add(pid)
        elif executable.endswith("/llama-server"):
            groups["review_model"].add(pid)
        elif "/Tara.app/Contents/" in executable:
            groups["tara"].add(pid)
    for group in groups.values():
        changed = True
        while changed:
            children = {pid for pid, (parent, _, _) in processes.items() if parent in group}
            changed = not children.issubset(group)
            group.update(children)
    return {name + "_rss_mb": round(sum(processes[p][1] for p in group) / 1024, 1)
            for name, group in groups.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--interval", type=float, default=15)
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("interval must be at least one second")
    try:
        with args.output.open("a", encoding="utf-8") as out:
            while True:
                out.write(json.dumps({"timestamp": time.time(), **sample()}) + "\n")
                out.flush()
                time.sleep(args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

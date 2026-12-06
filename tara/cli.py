"""Command line entry for Tara."""

from __future__ import annotations

import argparse
import sys

from tara.config import DATA_DIR, load
from tara.agent import Agent
from tara.memory import Memory
from tara.voice import Voice


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="tara", description="Talk to Tara on this Mac.")
    parser.add_argument("command", nargs="?", default="talk", choices=["talk", "chat", "say", "folders", "grant", "teach"])
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--quiet", action="store_true", help="Print replies without speaking.")
    args = parser.parse_intermixed_args(argv)

    settings = load()
    voice = Voice(settings.voice_name, settings.voice_rate)
    memory = Memory(DATA_DIR / "memory.sqlite")

    def confirm(question: str) -> bool:
        print(question)
        if not args.quiet:
            voice.speak(question + " Type yes or no.")
        try:
            answer = input("[yes/no] ").strip().lower()
        except EOFError:
            return False
        return answer in {"y", "yes"}

    try:
        if args.command == "say":
            text = " ".join(args.rest).strip() or "Hey. I'm Tara."
            print(text)
            if not args.quiet:
                voice.speak(text)
            return
        if args.command == "folders":
            print(settings.path)
            for folder in settings.folders:
                print(f"{folder['path']}  {folder['access']}")
            return
        if args.command == "grant":
            if len(args.rest) < 2:
                print("Usage: python3 -m tara grant <folder> <read-only|read-write>")
                return
            saved = settings.set_folder(args.rest[0], args.rest[1])
            print(f"{saved}  {args.rest[1]}")
            return
        if args.command == "teach":
            fact = " ".join(args.rest).strip()
            if not fact:
                print("Usage: python3 -m tara teach <something to remember>")
                return
            memory.remember(fact)
            print("Remembered.")
            return

        agent = Agent(settings, memory, confirm)
        _loop(args.command, agent, voice, speak=not args.quiet)
    finally:
        memory.close()


def _loop(mode: str, agent: Agent, voice: Voice, speak: bool) -> None:
    if mode == "talk":
        print("Tara is here and listening. Pause when you finish speaking. Say 'goodbye' to leave.")
    else:
        print("Tara is here. Type a line to talk. Type quit to leave.")
    while True:
        try:
            if mode == "talk":
                line = voice.listen()
            else:
                line = input("\nYou: ")
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if line.strip().lower() in {"quit", "exit", "goodbye", "goodbye tara"}:
            return
        if not line.strip():
            if mode == "talk":
                print("I missed that. Type it, or try the mic again.")
            continue
        print(f"You said: {line}")
        try:
            reply = agent.handle(line.strip())
        except Exception as exc:
            reply = str(exc)
        print(f"\nTara: {reply}")
        if speak:
            voice.speak(reply)


if __name__ == "__main__":
    main(sys.argv[1:])

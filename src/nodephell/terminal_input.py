# SPDX-License-Identifier: GPL-3.0-only

"""Read immediate package-browser keys while keeping normal line-input fallback."""

from __future__ import annotations

from collections.abc import Callable
import os
import select
import sys

from .errors import style_text


def choose_name(names, page, ask, say, *, label="Package", search=False):
    """Shared paginated, numbered browser with arrow keys and letter jumps."""
    page_size = 15
    if not names:
        say("No package releases found." if label == "Package" else f"No {label.lower()} entries found.")
        return None, 0
    pages = (len(names) + page_size - 1) // page_size
    page = min(page, pages - 1)
    while True:
        start = page * page_size
        stop = min(start + page_size, len(names))
        say(style_text(f"\n{label}s — page {page + 1}/{pages} ({len(names)} names)", "heading"))
        for index in range(start, stop):
            say(f"  {style_text(str(index + 1) + '.', 'option')} "
                f"{style_text(names[index], 'label')}")
        controls = []
        if page > 0:
            controls.append(f"{style_text('[←]', 'option')} Previous page")
        if page + 1 < pages:
            controls.append(f"{style_text('[→]', 'option')} Next page")
        controls.append(f"{style_text('[A–Z]', 'option')} Jump by first letter")
        if search:
            controls.append(f"{style_text('[/]', 'option')} Search")
        controls.append(f"{style_text('[Enter]', 'option')} Back")
        say("  " + "   ".join(controls))
        value = ask(f"{label} number + Enter, arrow key, or letter to jump: ").strip()
        value = {
            "\x1b[C": "right", "\x1bOC": "right",
            "\x1b[D": "left", "\x1bOD": "left",
        }.get(value, value.lower())
        try:
            number = int(value)
        except ValueError:
            number = 0
        if value in {"", "back", "quit"}:
            return None, page
        if search and value == "/":
            return "/", page
        if value in {"right", "next"}:
            page = min(page + 1, pages - 1)
        elif value in {"left", "prev", "previous"}:
            page = max(page - 1, 0)
        elif start < number <= stop:
            return names[number - 1], page
        elif len(value) == 1 and value.isascii() and value.isalpha():
            match = next((index for index, name in enumerate(names)
                          if name.casefold().startswith(value)), None)
            if match is None:
                say(f"No {label.lower()} names start with {value.upper()}.")
            else:
                page = match // page_size
        else:
            say(f"Choose a {label.lower()} number on this page, left/right, a letter, or Enter to go back.")


def read_browser_choice(message: str, fallback: Callable[[str], str] = input) -> str:
    try:
        import termios
        import tty
    except ImportError:
        return fallback(message)
    try:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            return fallback(message)
        descriptor = sys.stdin.fileno()
        original = termios.tcgetattr(descriptor)
        tty.setcbreak(descriptor, termios.TCSANOW)
    except (AttributeError, OSError, ValueError, termios.error):
        return fallback(message)

    def echo(text: str) -> None:
        sys.stdout.write(text)
        sys.stdout.flush()

    try:
        echo(message)
        entered: list[str] = []
        while True:
            key = os.read(descriptor, 1)
            if key in {b"", b"\x04"}:
                raise EOFError
            if key == b"\x03":
                raise KeyboardInterrupt
            if key == b"\x1b":
                sequence = b""
                for _ in range(8):
                    if not select.select([descriptor], [], [], 0.1)[0]:
                        break
                    byte = os.read(descriptor, 1)
                    if not byte:
                        break
                    sequence += byte
                    if len(sequence) >= 2 and 64 <= byte[0] <= 126:
                        break
                if sequence in {b"[C", b"OC", b"[D", b"OD"}:
                    echo("\n")
                    return "right" if sequence.endswith(b"C") else "left"
                if not sequence:
                    echo("\n")
                    return ""
                continue
            if key in {b"\r", b"\n"}:
                echo("\n")
                return "".join(entered)
            if key in {b"\x7f", b"\x08"}:
                if entered:
                    entered.pop()
                    echo("\b \b")
                continue
            if key.isascii() and key.isalpha() and not entered:
                echo(key.decode() + "\n")
                return key.decode().lower()
            if key == b"/" and not entered:
                echo("/\n")
                return "/"
            if key.isascii() and key.isalnum():
                entered.append(key.decode())
                echo(key.decode())
    finally:
        termios.tcsetattr(descriptor, termios.TCSADRAIN, original)

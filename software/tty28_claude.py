#!/usr/bin/env python3
"""Talk to Claude on the Model 28 teletype.

Type a question on the teletype keyboard and end it with CR LF. After a short
pause the answer prints. Keep typing right after CR LF to add another line to
the same question. Type NEW on a line by itself to start a fresh conversation.

Type GAME to play Aisle, Sam Barlow's one-move interactive fiction (1999). The
real story file runs in the dfrotz Z-machine interpreter and the teletype is
its terminal: Claude takes no part. Each command gives one ending, then the
story starts over. QUIT goes back to chat.

Needs: sudo apt install frotz, and the story file at ~/games/Aisle.z5 from
https://www.ifarchive.org/if-archive/games/zcode/Aisle.z5

The loop is half duplex: the printer prints what the keyboard sends, and the Pi
hears its own output. So the Pi never echoes the keyboard, and it throws away
what it hears while it prints.

Needs ANTHROPIC_API_KEY (or another credential the anthropic SDK reads).

Usage:
  tty28_claude.py              # chat on /dev/serial0
  tty28_claude.py --usos       # machine has unshift-on-space
  tty28_claude.py --dry        # no teletype: type on stdin, see the print on stdout
"""
import argparse
import sys
import textwrap
import os
import re
import select
import subprocess
import time
import unicodedata

import anthropic

LTRS, FIGS = 0x1F, 0x1B
NUL, CR, LF, SP = 0x00, 0x08, 0x02, 0x04

# index = Baudot code (US-TTY). \0 marks codes that do not print.
LETTERS = "\0E\nA SIU\rDRJNFCKTZLWHYPQOBG\0MXV\0"
FIGURES = "\x003\n- \a87\r$4',!:(5\")2#6019?&\0./;\0"
SKIP = "\0\n\r \a"
ENC = {ch: (i, LTRS) for i, ch in enumerate(LETTERS) if ch not in SKIP}
ENC.update({ch: (i, FIGS) for i, ch in enumerate(FIGURES) if ch not in SKIP})

MODEL = "claude-opus-5-6"
WIDTH = 72
IDLE = 1.5          # seconds of quiet after CR/LF before the question is sent
MAX_CHARS = 600     # longest answer that is printed (one minute of printing)
MAX_TURNS = 30      # start a fresh conversation after this many questions

SYSTEM = """You are on a 1950s Teletype Model 28 printer: 10 characters a second, \
upper case only, real paper and ink. Every character costs time, paper and ink.

Answer in as few and as small words as you can. A few words when that is enough, \
one short line most of the time, and never more than about 40 words unless the \
user asks for more. No greeting, no filler, do not repeat the question, do not \
offer more help. Plain text only: no markdown, no lists, no emoji.

Only these characters print: A-Z 0-9 space and - ? : $ ! & # ' ( ) . , ; / "
Write out anything else in words (PLUS, PERCENT, EQUALS).

The user types on the teletype keyboard. Their text arrives in upper case and \
may have typos or stray characters. Guess what they mean. Answer in the user's \
language; accents do not print."""

STORY = os.path.expanduser("~/games/Aisle.z5")
GAME_WORDS = ("GAME", "PLAY", "AISLE")
QUIT_WORDS = ("QUIT", "Q", "EXIT", "BYE")
# notes from the interpreter about the story file, not part of the story
WARNING = re.compile(r"^(Warning: .*\n(.*occurrences\).*\n)?| *\(occurrence \d+\) *\n)", re.M)

SWAP = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2026": "...", "\t": " ",
    "%": " PERCENT", "+": " PLUS ", "=": " EQUALS ", "@": " AT ", "*": "",
    "_": " ", "[": "(", "]": ")", "{": "(", "}": ")",
})


def clean(text, limit=MAX_CHARS):
    """Text as the printer can print it: upper case, known characters, wrapped."""
    text = unicodedata.normalize("NFD", text.translate(SWAP).upper())
    text = "".join(ch for ch in text if ch in ENC or ch in " \n")
    if limit and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + " ..."
    lines = []
    for para in text.split("\n"):
        para = " ".join(para.split())
        if para:
            lines.extend(textwrap.wrap(para, WIDTH))
    return lines


def encode(lines, fresh):
    """Baudot codes that print the lines. fresh: the paper is already on a new line."""
    out = [CR] + ([] if fresh else [LF]) + [LTRS]
    shift = LTRS
    for line in lines:
        for ch in line:
            if ch == " ":
                out.append(SP)
                if shift == FIGS:
                    shift = None    # a machine with unshift-on-space is now in letters
                continue
            code, need = ENC[ch]
            if shift != need:
                out.append(need)
                shift = need
            out.append(code)
        out.extend([CR, CR, LF, LTRS])   # the second CR gives the carriage time to return
        shift = LTRS
    return out


class Teletype:
    def __init__(self, port, usos):
        self.port = port
        self.usos = usos
        self.shift = LTRS
        self.fresh = True       # nothing printed on the current line yet

    def say(self, text, limit=MAX_CHARS):
        lines = clean(text, limit)
        if not lines:
            return
        codes = encode(lines, self.fresh)
        self.port.write(bytes(codes))
        self.port.flush()               # waits until the last character has left
        time.sleep(0.5)
        self.port.reset_input_buffer()  # drop our own echo from the loop
        self.shift = LTRS
        self.fresh = True

    def hear(self):
        """Wait for a question from the keyboard and return it."""
        buf = []
        ended = False
        last = time.monotonic()
        while True:
            b = self.port.read(1)
            now = time.monotonic()
            if not b:
                if ended and now - last >= IDLE:
                    text = " ".join("".join(buf).split())
                    if text:
                        return text
                    buf, ended = [], False
                continue
            last = now
            code = b[0] & 0x1F
            if code in (LTRS, FIGS):
                self.shift = code
            elif code == CR:
                ended = True
            elif code == LF:
                ended = True
                self.fresh = True
                buf.append(" ")
            elif code == SP:
                buf.append(" ")
                self.fresh = False
                if self.usos:
                    self.shift = LTRS
            elif code != NUL:
                ch = (LETTERS if self.shift == LTRS else FIGURES)[code]
                if ch not in SKIP:
                    buf.append(ch)
                    self.fresh = False
                    ended = False


class Console:
    """Stands in for the teletype with --dry."""
    def say(self, text, limit=MAX_CHARS):
        for line in clean(text, limit):
            print(line)

    def hear(self):
        while True:
            line = sys.stdin.readline()
            if not line:
                raise KeyboardInterrupt
            if line.strip():
                return line.strip().upper()


def call(client, system, messages):
    """One request to Claude. Returns (reply, None) or (None, text of the error)."""
    try:
        reply = client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            system=system,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=messages,
        )
    except anthropic.AuthenticationError:
        return None, "ERR: BAD KEY"
    except anthropic.RateLimitError:
        return None, "ERR: BUSY. TRY LATER"
    except anthropic.APIStatusError as e:
        print(f"api error {e.status_code}: {e.message}", flush=True)
        return None, f"ERR {e.status_code}"
    except anthropic.APIConnectionError:
        return None, "ERR: NO NET"
    return reply, None


def words(reply):
    return " ".join(b.text for b in reply.content if b.type == "text").strip()


def ask(client, history):
    """Send the conversation to Claude. Returns the text to print."""
    reply, err = call(client, SYSTEM, history)
    if err:
        return err
    if reply.stop_reason == "refusal":
        return "CAN'T HELP WITH THAT"
    text = words(reply)
    if not text:
        return "ERR: NO REPLY"
    # the whole content goes back, thinking blocks too: the API checks they are unchanged
    history.append({"role": "assistant", "content": reply.content})
    return text


def story_output(proc, quiet=1.0, limit=20):
    """What the interpreter prints until it goes quiet, waiting for input.

    Returns (text, prompted). prompted is False when the story waits for a key
    with no > prompt, which in Aisle means an ending was reached.
    """
    out = b""
    start = time.monotonic()
    while time.monotonic() - start < limit:
        ready, _, _ = select.select([proc.stdout], [], [], quiet if out else limit)
        if not ready:
            break
        chunk = os.read(proc.stdout.fileno(), 4096)
        if not chunk:
            break
        out += chunk
    text = WARNING.sub("", out.decode("latin-1")).rstrip()
    if text.endswith(">"):
        return text[:-1].rstrip(), True
    return text, False


def play(tty, story):
    """Run the story file in dfrotz with the teletype as its terminal, until QUIT."""
    cmd = ["dfrotz", "-m", "-p", "-Z", "0", "-w", "72", "-h", "999", story]
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    except FileNotFoundError:
        tty.say("ERR: NO DFROTZ")
        return
    with proc:
        try:
            def send(line):
                proc.stdin.write(line.encode("latin-1", "replace") + b"\n")

            story_output(proc)              # the title page, which waits for a key
            send("")
            tty.say(story_output(proc)[0], limit=None)
            while proc.poll() is None:
                text = tty.hear()
                print(f"> {text}", flush=True)
                if text in QUIT_WORDS:
                    break
                send(text)
                out, prompted = story_output(proc)
                print(f"< {out}", flush=True)
                tty.say(out, limit=None)
                if not prompted:
                    send("")                # any key: the story starts over
                    story_output(proc)      # the opening again: not printed twice
        finally:
            proc.kill()
    tty.say("BYE")


def chat(tty, story):
    client = anthropic.Anthropic()
    history = []
    tty.say("CLAUDE ON")
    while True:
        text = tty.hear()
        print(f"> {text}", flush=True)
        if text in GAME_WORDS:
            play(tty, story)
            continue
        if text == "NEW":
            history = []
            tty.say("OK")
            continue
        if len(history) >= 2 * MAX_TURNS:
            history = []
        history.append({"role": "user", "content": text})
        answer = ask(client, history)
        if history[-1]["role"] == "user":
            history.pop()           # no answer was stored: drop the question too
        print(f"< {answer}", flush=True)
        tty.say(answer)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default="/dev/serial0")
    ap.add_argument("--usos", action="store_true", help="machine has unshift-on-space")
    ap.add_argument("--story", default=STORY, help="Z-machine story file for GAME")
    ap.add_argument("--dry", action="store_true", help="use stdin/stdout, not the teletype")
    args = ap.parse_args()
    try:
        if args.dry:
            chat(Console(), args.story)
            return
        import serial
        with serial.Serial(args.dev, 75, bytesize=serial.FIVEBITS,
                           parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_TWO,
                           xonxoff=False, rtscts=False, timeout=0.2) as port:
            port.reset_input_buffer()
            chat(Teletype(port, args.usos), args.story)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

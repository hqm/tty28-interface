#!/usr/bin/env python3
"""Talk to Claude on the Model 28 teletype.

The teletype prints ": " when it waits for typing. Type a question on the
teletype keyboard. CR ends a line (the Pi sends the line feed), and a second
CR right after it sends the question, so a question can run over several
lines. Type NEW on a line by itself to start a fresh conversation.

Type AISLE to play Aisle, Sam Barlow's one-move interactive fiction (1999).
AISLE N prints YOU ARE IN THE AISLE in place of the opening text. AISLE FRENCH
(or FRANCAIS) and AISLE ENGLISH (or ANGLAIS) pick the language, and N can be
combined with either. The language sticks: plain AISLE plays in the language of
the last game. HELP or ? in chat prints these commands. The real story file runs in the dfrotz
Z-machine interpreter. Each command gives one ending, then the teletype asks
PLAY AGAIN? Y/N. Y or an empty line starts the story over, N leaves the game,
and anything else is taken as the next move. EXIT or QUIT goes back to chat.

The language, the home place and whether a game is on are noted in
~/.local/state/tty28-claude.json, so when the program starts again (a reboot, a
power cut, a crash) it goes straight back into a game that was on, in the same
language, and prints YOU ARE IN THE AISLE. After EXIT or QUIT it starts in chat.

The BREAK key (or BLANK: the Pi cannot tell them apart) stops the game, when a
game is on: it stops whatever is printing (at the end of the line), drops what
was typed, and asks START OVER? Y/N/Q. Y prints YOU ARE IN THE AISLE, Q leaves
the game, and anything else (a key hit by accident) carries on. In chat BREAK
does nothing, so an open loop (teletype switched off) cannot start a game.

The story's own parser only takes short commands in its own words. So what the
player types is tried as it is, and if the story does not take it, Claude
guesses a command built from the story's vocabulary (read from the story file).
The teletype asks DID YOU MEAN ...? Y/N. Y or an empty line plays it, N lets the
player type something else, EXIT leaves the game. Claude never writes story
text. In French mode (FRANCAIS / ENGLISH switch at any time) Claude also
translates the story's text to French.

Needs: sudo apt install frotz, and the story file at ~/games/Aisle.z5 from
https://www.ifarchive.org/if-archive/games/zcode/Aisle.z5

The loop is half duplex: the printer prints what the keyboard sends, and the Pi
hears its own output. So the Pi never echoes the keyboard, and it throws away
what it hears while it prints.

In chat Claude can search the web and fetch pages (weather, opening hours, a
recipe), with Anthropic's server-side web tools. Web search is billed per search
and must be on for the organization in the Claude Console. Questions with no
place named are answered for the teletype's home, NEWTONVILLE, MA 02460, USA
until LOCATION sets another: LOCATION alone prints it, LOCATION followed by a
place sets it. It is kept in the state file.

Needs ANTHROPIC_API_KEY (or another credential the anthropic SDK reads).

To start at boot, install tty28-claude.service (next to this file) as a systemd
user service. The steps are in that file.

Usage:
  tty28_claude.py              # chat on /dev/serial0
  tty28_claude.py --usos       # machine has unshift-on-space
  tty28_claude.py --dry        # no teletype: type on stdin, see the print on stdout
"""
import argparse
import json
import sys
import textwrap
import os
import pathlib
import re
import select
import shutil
import subprocess
import termios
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
language; accents do not print.

You can search the web and fetch pages. Use them for things that change or that you do not know: weather, opening hours, prices, news, a recipe from a named site. Do not use them when you already know the answer. Never print a URL or name a source unless the user asks. Give the fact itself, not where to look. A recipe or a forecast may run longer than 40 words, but keep it as short as it can be and still be used."""

# Claude's own web tools: they run on Anthropic's servers, nothing runs on the Pi
WEB = [
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 6},
    {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 6,
     "max_content_tokens": 20000},
]

STORY = os.path.expanduser("~/games/Aisle.z5")
STATE = os.path.expanduser("~/.local/state/tty28-claude.json")
PLACE = "NEWTONVILLE, MA 02460, USA"     # home of the teletype until LOCATION sets another
YES_WORDS = ("", "Y", "YES", "O", "OUI")
NO_WORDS = ("N", "NO", "NON")
QUIT_WORDS = ("QUIT", "Q", "EXIT", "BYE", "QUITTER")
LANG_WORDS = {"ENGLISH": False, "ANGLAIS": False, "FRENCH": True, "FRANCAIS": True}
# words of the story's parser that would stop or confuse the interpreter
META = set("save restore restart quit q undo script noscript unscript transcrip "
           "verbose brief normal long short superbrie notify nouns pronouns objects "
           "places score full fullscore oops again g".split())

TO_COMMAND = """The player is playing {title}, a piece of interactive fiction, on \
a teletype. The story has an old-style parser. It only takes short commands made \
of its own words: a verb first, then maybe a noun, then maybe a preposition and a \
second noun. Examples of the form: TAKE GNOCCHI, ASK WOMAN ABOUT ROME, SING, \
LOOK AT TROLLEY.

The player types freely, in English or French. Turn what they typed into the one \
command, in English, that best does what they mean. Use only words from the \
vocabulary below (long words are cut to 9 letters there, and may be typed in \
full). Stay with what the player asked for: pick the closest command, not a \
more interesting, safer or kinder one.

Reply with the command alone on one line: no explanation, no punctuation, \
nothing before or after it. If nothing the player \
typed can be a command in this story, reply with a single ?

You may also be shown what the story answered when the player's own words \
were sent to it. If that answer shows the story did understand them (it is not \
a parser complaint), reply ?

The scene as the story opens:
{scene}

Verbs: {verbs}
Prepositions: {preps}
Other words: {others}"""

TO_FRENCH = """Translate the text you are given, from a piece of interactive \
fiction, into French. Stay faithful to the author's words and tone, add nothing, \
and do not make it longer than you must. It will print on an upper-case \
teletype. Reply with the translation only."""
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


# seconds a character takes: start, 5 data and 2 stop bits at 75 baud, and a hair
# more so the Pi never gets ahead of the line
CHAR_TIME = 8 / 75 * 1.005

PROMPT = ": "       # printed when the teletype waits for typing (there is no > on the type basket)

HELP = """\
AISLE - PLAY THE GAME
AISLE N - SKIP THE INTRO
AISLE FRENCH / AISLE ENGLISH - PICK THE LANGUAGE. IT STAYS.
IN THE GAME: EXIT TO LEAVE, BREAK KEY TO START OVER
TO SEND: CAR RET TWICE. ONE CAR RET STARTS A NEW LINE
LOCATION - SHOW HOME. LOCATION PARIS, FRANCE - SET IT
NEW - NEW CHAT
ANYTHING ELSE - ASK CLAUDE"""


class Break(Exception):
    """The BREAK key was pressed."""


# The BREAK key opens the loop. On this interface most presses reach the Pi as
# plain 0 characters (one for a tap, a run while the key is held), and now and
# then as a break the tty driver flags (0xFF 0 0 once PARMRK is set). Both hold
# a 0, and nothing the Pi prints does, so any 0 heard is taken as BREAK. The
# BLANK key also sends a 0, so it acts as BREAK too.
MARK = b"\xff\x00\x00"


class Teletype:
    def __init__(self, port, usos):
        # PARMRK: a flagged break arrives as MARK. No 5-bit character is 0xFF.
        attrs = termios.tcgetattr(port.fd)
        attrs[0] = (attrs[0] | termios.PARMRK) & ~(termios.IGNBRK | termios.BRKINT)
        termios.tcsetattr(port.fd, termios.TCSANOW, attrs)
        # The UART's FIFO holds a lone key back 0.43 s at 75 baud, too long for the
        # LF that answers a CR (see tty28_nofifo.py). Done last: setting the port
        # up turns the FIFO back on.
        helper = pathlib.Path(__file__).with_name("tty28_nofifo.py")
        done = subprocess.run(["sudo", "-n", sys.executable, str(helper)],
                              capture_output=True, text=True)
        print((done.stdout or done.stderr).strip() or "FIFO: no word from the helper", flush=True)
        self.port = port
        self.early = b""        # typing that came in while the prompt's echo was awaited
        self.usos = usos
        self.shift = LTRS
        self.fresh = True       # nothing printed on the current line yet

    def send(self, codes):
        """Put the codes on the line, and return when the last one has left.

        One at a time, a character time apart: with the FIFO off the UART holds a
        single character, and the kernel driver, handed more, loses most of them.
        """
        start = time.monotonic()
        for i, code in enumerate(codes):
            wait = start + i * CHAR_TIME - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.port.write(bytes([code]))
        self.port.flush()

    def say(self, text, limit=MAX_CHARS):
        lines = clean(text, limit)
        if not lines:
            return
        for i, line in enumerate(lines):    # a line at a time, so BREAK can stop a long print
            self.send(encode([line], self.fresh))
            self.fresh = True
            if i == len(lines) - 1:
                time.sleep(0.5)
            # what we hear now is our own echo from the loop: dropped, but for a break
            if b"\x00" in self.port.read(self.port.in_waiting):
                self.broken()
        self.shift = LTRS

    def prompt(self):
        """Print PROMPT, with no line end: the sign that the teletype is waiting for typing."""
        codes = [] if self.fresh else [CR, CR, LF]
        for ch in PROMPT:
            codes += [SP] if ch == " " else [FIGS, ENC[ch][0]]
        codes.append(LTRS)              # the keyboard sends no shift of its own
        self.send(codes)
        # Drop our own echo and nothing else: the user may start typing at once, and
        # with the loop supply off there is no echo at all.
        until = time.monotonic() + 0.6
        for code in codes:
            b = b""
            while not b and time.monotonic() < until:
                b = self.port.read(1)
            if b != bytes([code]):
                self.early = b
                break
        self.shift = LTRS
        self.fresh = False

    def broken(self):
        """A break was heard: wait for the loop to go quiet, then raise Break."""
        print("BREAK", flush=True)
        while self.port.read(1):
            pass
        self.port.reset_input_buffer()
        self.early = b""
        self.shift = LTRS
        raise Break

    def feed(self):
        """The user hit CR: send the line feed for them."""
        time.sleep(0.03)                # let the key's stop bits end before our start bit
        self.send([LF])
        self.fresh = True
        until = time.monotonic() + 0.3
        b = b""
        while not b and time.monotonic() < until:
            b = self.port.read(1)
        # b is our own LF back from the loop, or nothing (loop supply off). Anything
        # else is a key hit while the LF was on the line: the two ran together and
        # the character is lost, but for a CR, which is kept for the caller.
        if b in (MARK[:1], b"\x00", bytes([CR])):
            self.early = b
        elif b and b != bytes([LF]):
            print(f"  lost a key during the line feed: {b.hex()}", flush=True)

    def hear(self, blank=False):
        """Wait for typing from the keyboard and return it as one line.

        CR ends a line, and the Pi sends the LF. A second CR with nothing typed
        since sends the message, so it can run over several lines.

        blank: a CR with nothing typed at all returns "" at once.
        """
        self.prompt()
        buf = []
        armed = False                   # the last key was CR: one more sends the message
        while True:
            b, self.early = self.early or self.port.read(1), b""
            if not b:
                continue
            if b == MARK[:1]:
                self.port.read(2)
                self.broken()
            if b == b"\x00":
                self.broken()
            code = b[0] & 0x1F
            if code in (LTRS, FIGS):
                self.shift = code
            elif code == CR:
                text = " ".join("".join(buf).split())
                if armed or (blank and not text):
                    if text or blank:
                        return text
                    buf, armed = [], False
                    self.prompt()       # nothing typed: still waiting
                    continue
                armed = True
                buf.append(" ")
                self.feed()
            elif code == LF:
                self.fresh = True       # the user's own LF: allowed, and not counted
                buf.append(" ")
            elif code == SP:
                buf.append(" ")
                self.fresh = False
                armed = False
                if self.usos:
                    self.shift = LTRS
            else:
                ch = (LETTERS if self.shift == LTRS else FIGURES)[code]
                if ch not in SKIP:
                    buf.append(ch)
                    self.fresh = False
                    armed = False


class Console:
    """Stands in for the teletype with --dry."""
    def say(self, text, limit=MAX_CHARS):
        for line in clean(text, limit):
            print(line)

    def hear(self, blank=False):
        print(PROMPT, end="", flush=True)
        while True:
            line = sys.stdin.readline()
            if not line:
                raise KeyboardInterrupt
            if line.strip() == "/break":        # stands in for the BREAK key
                raise Break
            if line.strip() or blank:
                return line.strip().upper()


def call(client, system, messages, max_tokens=2000, tools=None):
    """One request to Claude. Returns (reply, None) or (None, text of the error)."""
    try:
        reply = client.beta.messages.create(
            model=MODEL,
            max_tokens=max_tokens,
            system=system,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=messages,
            **({"tools": tools} if tools else {}),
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
    """The reply's text. After a web search, only what follows the last result."""
    parts = []
    for b in reply.content:
        if b.type == "text":
            parts.append(b.text)    # an answer with citations comes as several text blocks
        elif b.type != "thinking":
            parts = []              # a tool call or its result: what came before was not the answer
    return "".join(parts).strip()


def ask(client, history, place):
    """Send the conversation to Claude. Returns the text to print."""
    # The place and time ride on the user's turn, not in the system prompt: the
    # API ties the thinking blocks in the history to the system prompt they were
    # made under, and answers 400 once it changes (the clock did, each minute).
    system = SYSTEM + ("\n\nEach user turn starts with a line in square brackets, "
                       "added by the teletype program: where the teletype is and the "
                       "time there. Take that as the place when the user names none "
                       "(weather, shops, what is near). Do not mention the line.")
    history[-1]["content"] = (f"[{place}. {time.strftime('%A %d %B %Y, %H:%M')}]\n"
                              + history[-1]["content"])
    start = len(history)
    for _ in range(4):
        reply, err = call(client, system, history, max_tokens=4000, tools=WEB)
        if err or reply.stop_reason == "refusal":
            del history[start:]
            return err or "CAN'T HELP WITH THAT"
        for b in reply.content:
            if b.type == "server_tool_use":
                print(f"  {b.name}: {json.dumps(b.input)[:200]}", flush=True)
        # the whole content goes back, thinking blocks and web results too: the API
        # checks they are unchanged
        history.append({"role": "assistant", "content": reply.content})
        if reply.stop_reason != "pause_turn":   # paused: a long web turn, ask again to go on
            break
    text = words(reply)
    if reply.stop_reason == "pause_turn" or not text:
        del history[start:]
        return "ERR: NO REPLY"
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


def vocabulary(story):
    """The words the story's parser knows, from the Z-machine dictionary.

    Returns (verbs, prepositions, other words), using the flags Inform stores
    with each word.
    """
    a2 = " \n0123456789.,!?_#'\"/\\-:()"
    with open(story, "rb") as f:
        m = f.read()
    d = int.from_bytes(m[8:10], "big")
    d += 1 + m[d]                               # skip the word separators
    size, count = m[d], int.from_bytes(m[d + 1:d + 3], "big")
    verbs, preps, others = [], [], []
    for i in range(count):
        entry = m[d + 3 + i * size:d + 3 + (i + 1) * size]
        word, alphabet = "", 0
        for k in (0, 2, 4):
            packed = int.from_bytes(entry[k:k + 2], "big")
            for z in ((packed >> 10) & 31, (packed >> 5) & 31, packed & 31):
                if z in (4, 5):
                    alphabet = z - 3            # next character is from A1 or A2
                    continue
                if z >= 6 and alphabet < 2:
                    word += chr(ord("a") + z - 6)
                elif z > 6:
                    word += a2[z - 6]
                alphabet = 0
        if not word.isalpha() or word in META:
            continue
        flags = entry[6]
        (verbs if flags & 1 else preps if flags & 8 else others).append(word)
    return verbs, preps, others


def to_french(client, text, cache):
    """The story's text in French. Falls back to the English if Claude fails."""
    if text not in cache:
        reply, err = call(client, TO_FRENCH, [{"role": "user", "content": text}], 4000)
        if err or reply.stop_reason == "refusal" or not words(reply):
            return text
        cache[text] = words(reply)
    return cache[text]


def noted(state):
    """What note() left: {"game": bool, "french": bool, "place": str}, with defaults."""
    try:
        got = json.loads(pathlib.Path(state).read_text())
        return {"game": bool(got["game"]), "french": bool(got["french"]),
                "place": str(got.get("place") or PLACE)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"game": False, "french": False, "place": PLACE}


def note(state, **changes):
    """Note for the next start: is a game on, the language of games, the home place."""
    path = pathlib.Path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**noted(state), **changes}))


def play(tty, story, client, french, opening=True, state=STATE):
    """Run the story file in dfrotz with the teletype as its terminal, until QUIT."""
    # a service started at boot has no /usr/games (where apt puts dfrotz) on its PATH
    dfrotz = shutil.which("dfrotz") or "/usr/games/dfrotz"
    cmd = [dfrotz, "-m", "-p", "-Z", "0", "-w", "72", "-h", "999", story]
    try:
        verbs, preps, others = vocabulary(story)
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    except FileNotFoundError as e:
        print(f"ERR: {e}", flush=True)
        tty.say("ERR: NO DFROTZ" if e.filename == dfrotz else "ERR: NO STORY FILE")
        return
    cache = {}

    def show(text):
        print(f"< {text}", flush=True)
        tty.say(to_french(client, text, cache) if french else text, limit=None)

    with proc:
        try:
            def turn(line):
                """Send one line to the story. Returns (its answer, ended)."""
                proc.stdin.write(line.encode("latin-1", "replace") + b"\n")
                out, prompted = story_output(proc)
                if not prompted:
                    proc.stdin.write(b"\n")     # any key: the story starts over
                    story_output(proc)          # the opening again: not printed twice
                return out, not prompted

            story_output(proc)                  # the title page, which waits for a key
            proc.stdin.write(b"\n")
            scene = story_output(proc)[0]
            system = TO_COMMAND.format(
                title=os.path.splitext(os.path.basename(story))[0], scene=scene,
                verbs=" ".join(verbs), preps=" ".join(preps), others=" ".join(others))
            known = {w[:9] for w in verbs + preps + others}
            note(state, game=True, french=french)
            def here():
                tty.say("VOUS ETES DANS L'ALLEE." if french else "YOU ARE IN THE AISLE.")

            def again():
                """After an ending, offer another go. False: leave. Else the next move, or None."""
                tty.say("REJOUER? O/N" if french else "PLAY AGAIN? Y/N")
                reply = tty.hear(blank=True)
                if reply in QUIT_WORDS or reply in NO_WORDS:
                    print(f"> {reply}", flush=True)
                    return False
                if reply in YES_WORDS:
                    print(f"> {reply or 'Y'}", flush=True)
                    here()
                    return None
                return reply                    # something else typed: take it as the next move

            if opening:
                show(scene)
            elif opening is False:
                here()                          # None: carry on with no line printed

            def guess(text, answer):
                """Claude's best guess at the story command for what the player typed."""
                ask = f"Player typed: {text}"
                if answer:
                    ask += f"\nThe story answered: {answer}"
                reply, err = call(client, system, [{"role": "user", "content": ask}])
                if err or reply.stop_reason == "refusal" or not words(reply):
                    return None
                print(f"  claude: {words(reply)}", flush=True)
                # only a line made of the story's own words counts as a command
                for command in reversed(words(reply).upper().splitlines()):
                    parts = command.lower().split()
                    if parts and all(w[:9] in known for w in parts) and parts[0] not in META:
                        return " ".join(command.split())
                return None

            text = None
            while proc.poll() is None:
                if text is None:
                    text = tty.hear()
                print(f"> {text}", flush=True)
                line, text = text, None
                if line in QUIT_WORDS:
                    break
                if line in LANG_WORDS:
                    french = LANG_WORDS[line]
                    note(state, game=True, french=french)
                    tty.say("FRANCAIS" if french else "ENGLISH")
                    continue
                if line.split()[0].lower() in META:
                    tty.say("NON" if french else "NO")
                    continue
                answer = None
                if not french:
                    answer, ended = turn(line)  # the story's own parser gets first try
                    if ended:
                        show(answer)
                        text = again()
                        if text is False:
                            break
                        continue
                command = guess(line, answer)
                if command is None or command == line:
                    if answer:
                        show(answer)
                    else:
                        tty.say("PAS COMPRIS")
                    continue
                tty.say(f"VOULEZ-VOUS DIRE {command}? O/N" if french
                        else f"DID YOU MEAN {command}? Y/N")
                reply = tty.hear(blank=True)
                if reply in QUIT_WORDS:
                    break
                if reply in YES_WORDS:
                    print(f"> {reply or 'Y'}", flush=True)
                    answer, ended = turn(command)
                    show(answer)
                    if ended:
                        text = again()
                        if text is False:
                            break
                elif reply in NO_WORDS:
                    print(f"> {reply}", flush=True)
                else:
                    text = reply                # something else typed: take it as the next move
        finally:
            proc.kill()
    note(state, game=False, french=french)                  # left by QUIT: a restart goes to chat
    tty.say("AU REVOIR" if french else "BYE")


def chat(tty, story, state=STATE):
    client = anthropic.Anthropic()
    history = []

    def game(french, opening):
        """Play until QUIT. BREAK asks first: start over, carry on, or quit."""
        while True:
            try:
                return play(tty, story, client, french, opening, state)
            except Break:
                french = noted(state)["french"]
            reply = None
            while reply is None:
                try:                            # BREAK by accident: only Y starts over
                    tty.say("RECOMMENCER? O/N/Q" if french else "START OVER? Y/N/Q")
                    reply = tty.hear(blank=True)
                except Break:
                    pass                        # BREAK again: ask again
            print(f"> {reply}", flush=True)
            if reply in QUIT_WORDS:
                note(state, game=False, french=french)
                tty.say("AU REVOIR" if french else "BYE")
                return
            opening = False if reply and reply in YES_WORDS else None

    def turn():
        nonlocal history
        text = tty.hear()
        print(f"> {text}", flush=True)
        if text in ("HELP", "?", "AIDE"):
            tty.say(HELP)
            return
        if text.split()[0] == "LOCATION":
            place = text[len("LOCATION"):].strip()
            if place:
                note(state, place=place)
            tty.say("HOME: " + noted(state)["place"])
            return
        if text.split()[0] == "AISLE":
            options = text.split()[1:]
            french = noted(state)["french"]     # the language of the last game, unless one is named
            for word in options:
                french = LANG_WORDS.get(word, french)
            game(french, "N" not in options)
            return
        if text == "NEW":
            history = []
            tty.say("OK")
            return
        if len(history) >= 2 * MAX_TURNS:
            history = []
        history.append({"role": "user", "content": text})
        answer = ask(client, history, noted(state)["place"])
        if history[-1]["role"] == "user":
            history.pop()           # no answer was stored: drop the question too
        print(f"< {answer}", flush=True)
        tty.say(answer)

    try:
        last = noted(state)
        if last["game"]:            # a game was on when the program stopped
            game(last["french"], False)
        else:
            tty.say("CLAUDE ON")
    except Break:
        pass
    while True:
        try:
            turn()
        except Break:
            pass                    # in chat BREAK only drops the line or cuts the print short


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default="/dev/serial0")
    ap.add_argument("--usos", action="store_true", help="machine has unshift-on-space")
    ap.add_argument("--story", default=STORY, help="Z-machine story file for GAME")
    ap.add_argument("--state", default=STATE, help="where a game in progress is noted")
    ap.add_argument("--dry", action="store_true", help="use stdin/stdout, not the teletype")
    args = ap.parse_args()
    try:
        if args.dry:
            chat(Console(), args.story, args.state)
            return
        import serial
        with serial.Serial(args.dev, 75, bytesize=serial.FIVEBITS,
                           parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_TWO,
                           xonxoff=False, rtscts=False, timeout=0.2) as port:
            port.reset_input_buffer()
            chat(Teletype(port, args.usos), args.story, args.state)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

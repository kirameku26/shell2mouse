"""Run a real ZLE against a small, deterministic VT terminal over a PTY."""
import codecs
import errno
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import signal
import struct
import tempfile
import termios
import time
import unicodedata
import unittest


ROOT = Path(__file__).resolve().parents[1]
CSI = re.compile(r"\x1b\[([\x20-\x3f]*)([\x40-\x7e])")
SNAPSHOT = re.compile(r"SNAP:(\d+):(\d+):(\d+):([^\r\n]*)\r?\n")
ZSH = os.environ.get("TEST_ZSH", "zsh")


class Terminal:
    """Interpret cursor motion and answer the queries emitted by the plugin."""

    def __init__(self, columns, rows, modes, respond):
        self.columns, self.rows = columns, rows
        self.x = self.y = 1
        self.wrap = False
        self.saved = (1, 1)
        self.modes = set(modes)
        self.respond = respond
        self.events = []
        self.pending = ""
        self.text = ""
        self.utf8 = codecs.getincrementaldecoder("utf-8")("replace")
        self.before_cursor_report = b""
        self.reports = True
        self.cell_size = None
        self.deferred_size = b""
        self.defer_size = False
        self.cursor_queries_since_size = 0

    def size(self, columns, rows):
        self.columns, self.rows = columns, rows
        self.x, self.y = min(self.x, columns), min(self.y, rows)
        self.wrap = False

    def csi(self, parameters, command):
        private = parameters.startswith("?")
        fields = parameters.removeprefix("?").removesuffix("$").split(";")
        values = [int(field or 0) for field in fields if not field or field.isdigit()]
        n = (values or [0])[0] or 1
        if private and command in "hl":
            for mode in values:
                self.events.append((command, mode))
                if command == "h":
                    self.modes.add(mode)
                else:
                    self.modes.discard(mode)
        elif private and command == "p" and parameters.endswith("$"):
            if self.respond:
                if n == 1016 and not self.cell_size:
                    status = 0
                else:
                    status = 1 if n in self.modes else 2
                reply = f"\x1b[?{n};{status}$y".encode()
                if n == 1016 and n not in self.modes:
                    reply += self.deferred_size
                    self.deferred_size = b""
                return reply
        elif command == "n" and n == 6:
            if self.reports:
                key, self.before_cursor_report = self.before_cursor_report, b""
                reply = key + f"\x1b[{self.y};{self.x}R".encode()
                if self.deferred_size:
                    self.cursor_queries_since_size += 1
                    if self.cursor_queries_since_size == 2:
                        reply += self.deferred_size
                        self.deferred_size = b""
                return reply
        elif command == "t" and n == 16 and self.cell_size:
            height, width = self.cell_size
            reply = f"\x1b[6;{height};{width}t".encode()
            if self.defer_size:
                self.deferred_size = reply
                self.cursor_queries_since_size = 0
                return b""
            return reply
        elif command in "ABCDGHfEFd":
            self.wrap = False
            if command in "AEF":
                self.y += n if command == "E" else -n
                if command != "A":
                    self.x = 1
            elif command == "B":
                self.y += n
            elif command == "C":
                self.x += n
            elif command == "D":
                self.x -= n
            elif command == "G":
                self.x = n
            elif command == "d":
                self.y = n
            else:
                self.y, self.x = n, (values[1] or 1) if len(values) > 1 else 1
            self.x = min(max(self.x, 1), self.columns)
            self.y = min(max(self.y, 1), self.rows)
        elif command == "s":
            self.saved = (self.x, self.y)
        elif command == "u":
            self.x, self.y = self.saved
            self.wrap = False
        return b""

    def feed(self, data):
        decoded = self.utf8.decode(data)
        self.text += decoded
        self.pending += decoded
        replies = bytearray()
        i = 0
        while i < len(self.pending):
            char = self.pending[i]
            if char == "\x1b":
                if i + 1 >= len(self.pending):
                    break
                if self.pending[i + 1] == "[":
                    match = CSI.match(self.pending, i)
                    if not match:
                        break
                    replies += self.csi(*match.groups())
                    i = match.end()
                    continue
                if self.pending[i + 1] in "()]":
                    if self.pending[i + 1] == "]":
                        end = re.search(r"\x07|\x1b\\", self.pending[i + 2 :])
                        if not end:
                            break
                        i += 2 + end.end()
                    else:
                        if i + 2 >= len(self.pending):
                            break
                        i += 3
                    continue
                if self.pending[i + 1] == "M":
                    self.y = max(1, self.y - 1)
                    self.wrap = False
                i += 2
                continue
            if char == "\r":
                self.x = 1
                self.wrap = False
            elif char == "\n":
                self.y = min(self.rows, self.y + 1)
                self.wrap = False
            elif char == "\b":
                self.x = max(1, self.x - 1)
                self.wrap = False
            elif char == "\t":
                self.x = min(self.columns, ((self.x - 1) // 8 + 1) * 8 + 1)
            elif char.isprintable() and not unicodedata.combining(char):
                width = 2 if unicodedata.east_asian_width(char) in "WF" else 1
                if self.wrap or self.x + width - 1 > self.columns:
                    self.x, self.y = 1, min(self.rows, self.y + 1)
                self.x += width
                self.wrap = self.x > self.columns
                self.x = min(self.x, self.columns)
            i += 1
        self.pending = self.pending[i:]
        return bytes(replies)


class Shell:
    def __init__(self, columns=40, rows=12, modes=(), respond=True, options=""):
        self.terminal = Terminal(columns, rows, modes, respond)
        self.directory = tempfile.TemporaryDirectory()
        rc = Path(self.directory.name) / ".zshrc"
        rc.write_text(
            """
bindkey -e
ZSH_MOUSE_DRAG_SELECT=false
PROMPT='p> '
RPROMPT=
existing_init() { (( ++init_calls )); }
existing_finish() { (( ++finish_calls )); }
zle -N zle-line-init existing_init
zle -N zle-line-finish existing_finish
snapshot() {
    zle -I
    print -r -- "SNAP:$CURSOR:$MARK:$REGION_ACTIVE:${(V)BUFFER}"
}
zle -N snapshot
bindkey -M emacs '^X^P' snapshot
bindkey -M viins '^X^P' snapshot
bindkey -M vicmd '^X^P' snapshot
mouse_off() { zsh-mouse disable; }
mouse_on() { zsh-mouse enable; }
zle -N mouse_off
zle -N mouse_on
bindkey '^X^T' mouse_off
bindkey '^X^E' mouse_on
exit_while_editing() { exit 0; }
zle -N exit_while_editing
bindkey '^X^O' exit_while_editing
"""
            + options
            + '\nsource "$PLUGIN"\nsource "$PLUGIN"\n',
            encoding="utf-8",
        )
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
                environment = dict(os.environ, TERM="xterm-256color", LC_ALL="en_US.UTF-8",
                                   ZDOTDIR=self.directory.name, PLUGIN=str(ROOT / "zsh-mouse.plugin.zsh"))
                environment.pop("COLUMNS", None)
                environment.pop("LINES", None)
                for variable in ("TERM_PROGRAM", "TERM_PROGRAM_VERSION", "TMUX", "STY", "SSH_CONNECTION"):
                    environment.pop(variable, None)
                os.execvpe(ZSH, [ZSH, "-di"], environment)
            finally:
                os._exit(127)
        self.eof = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        os.close(self.fd)
        try:
            os.kill(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(self.pid, 0)
        self.directory.cleanup()

    def send(self, data):
        os.write(self.fd, data.encode() if isinstance(data, str) else data)

    def pump(self, timeout):
        if self.eof or not select.select([self.fd], [], [], timeout)[0]:
            return
        try:
            data = os.read(self.fd, 65536)
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
            data = b""
        if data:
            reply = self.terminal.feed(data)
            if reply:
                self.send(reply)
        else:
            self.eof = True

    def wait(self, condition):
        until = time.monotonic() + 3
        while not condition() and not self.eof and time.monotonic() < until:
            self.pump(max(0, until - time.monotonic()))
        if not condition():
            raise AssertionError(f"PTY condition failed. Output: {self.terminal.text!r}")

    def idle(self):
        while select.select([self.fd], [], [], 0.05)[0] and not self.eof:
            self.pump(0)

    def ready(self, tracking=1000):
        self.wait(lambda: tracking in self.terminal.modes)
        self.idle()

    def input(self, text):
        self.send(text)
        self.idle()

    def paste(self, text):
        self.input(f"\x1b[200~{text}\x1b[201~")

    def mouse(self, x, y, button=0, release=False):
        self.input(f"\x1b[<{button};{x};{y}{'m' if release else 'M'}")

    def snapshot(self):
        start = len(self.terminal.text)
        self.send(b"\x18\x10")
        self.wait(lambda: SNAPSHOT.search(self.terminal.text[start:]))
        cursor, mark, region, buffer = SNAPSHOT.search(self.terminal.text[start:]).groups()
        self.idle()
        return int(cursor), int(mark), int(region), buffer

    def resize(self, columns, rows):
        self.terminal.size(columns, rows)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        self.idle()


class MousePTYTests(unittest.TestCase):
    def test_ascii_and_existing_keys(self):
        with Shell() as shell:
            shell.ready()
            shell.input("abcdef")
            shell.mouse(6, 1)
            self.assertEqual(shell.snapshot(), (2, 0, 0, "abcdef"))
            shell.input("\x1b[D!")
            self.assertEqual(shell.snapshot()[::3], (2, "a!bcdef"))

    def test_japanese_combining_and_emoji(self):
        with Shell(options="setopt combiningchars") as shell:
            shell.ready()
            shell.input("a日本e\u0301🐈x")
            shell.mouse(7, 1)
            self.assertEqual(shell.snapshot()[0], 2)
            shell.mouse(10, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 5)

    def test_multiline_prompt_and_buffer(self):
        option = "PROMPT=$'header\\n%F{red}p>%f '; RPROMPT='right'"
        with Shell(options=option) as shell:
            shell.ready()
            shell.paste("abc\ndef")
            shell.mouse(2, 3)
            self.assertEqual(shell.snapshot()[0], 5)
            shell.mouse(37, shell.terminal.y - 1)
            self.assertEqual(shell.snapshot()[0], 5)

    def test_wrapping_and_resize(self):
        with Shell(columns=10) as shell:
            shell.ready()
            shell.input("abcdefghijkl")
            shell.mouse(3, 2)
            self.assertEqual(shell.snapshot()[0], 9)
            shell.resize(12, 12)
            # A resize can redraw at a different screen row, so get the
            # displayed anchor before selecting a known second-row cell.
            shell.input("\x01")
            shell.mouse(2, shell.terminal.y + 1)
            self.assertEqual(shell.snapshot()[0], 10)

    def test_modes_reset_on_accept_interrupt_and_exit(self):
        with Shell() as shell:
            shell.ready()
            shell.input("print -r -- EXECUTED\r")
            shell.ready()
            self.assertIn("\x1b[?1000l\x1b[?1006l", shell.terminal.text.split("\r\nEXECUTED")[0])
            shell.input("discard\x03")
            shell.wait(lambda: shell.terminal.events.count(("l", 1006)) >= 2)
            shell.ready()
            shell.input("exit\r")
            shell.wait(lambda: shell.eof)
            self.assertFalse(shell.terminal.modes & {1000, 1006})

    def test_exit_from_widget(self):
        with Shell() as shell:
            shell.ready()
            shell.send(b"\x18\x0f")
            shell.wait(lambda: shell.eof)
            self.assertFalse(shell.terminal.modes & {1000, 1006})

    def test_preexisting_modes_and_no_mode_report(self):
        with Shell(modes={1003, 1006}) as shell:
            shell.idle()
            shell.input("zsh-mouse status\r")
            self.assertIn("already owned", shell.terminal.text)
            self.assertEqual(shell.terminal.modes & {1000, 1002, 1003, 1006}, {1003, 1006})
            self.assertNotIn(("l", 1006), shell.terminal.events)
        with Shell(respond=False) as shell:
            shell.wait(lambda: "p> " in shell.terminal.text)
            shell.input("typed")
            self.assertEqual(shell.snapshot()[3], "typed")
            self.assertNotIn(("h", 1006), shell.terminal.events)

    def test_tab_and_wrapped_wide_character(self):
        with Shell(columns=10) as shell:
            shell.ready()
            shell.paste("a\tb")
            shell.mouse(6, 1)
            self.assertEqual(shell.snapshot()[0], 1)
            shell.mouse(7, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 2)
        with Shell(columns=10) as shell:
            shell.ready()
            shell.input("abcdef日z")
            shell.mouse(2, 2)
            self.assertEqual(shell.snapshot()[0], 7)

    def test_click_with_cursor_at_origin_and_suggestion(self):
        option = '''
suggest() { POSTDISPLAY='suggestion'; }
autoload -Uz add-zle-hook-widget
add-zle-hook-widget line-pre-redraw suggest
'''
        with Shell(options=option) as shell:
            shell.ready()
            shell.input("abcdef\x01")
            shell.mouse(14, 1)
            self.assertEqual(shell.snapshot()[0], 0)
            shell.mouse(7, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 3)

    def test_selection(self):
        with Shell(options="ZSH_MOUSE_DRAG_SELECT=true") as shell:
            shell.ready(1002)
            shell.input("abcdef")
            shell.mouse(4, 1)
            shell.mouse(8, 1, button=32)
            shell.mouse(8, 1, release=True)
            self.assertEqual(shell.snapshot(), (4, 0, 1, "abcdef"))
            shell.mouse(6, shell.terminal.y, button=4)
            self.assertEqual(shell.snapshot(), (2, 0, 1, "abcdef"))
        for click_count, expected in [(2, (8, 4, 1)), (3, (13, 0, 1))]:
            with self.subTest(click_count=click_count), Shell(options="ZSH_MOUSE_DOUBLE_CLICK=true") as shell:
                shell.ready()
                shell.input("one word last")
                for _ in range(click_count):
                    shell.send(b"\x1b[<0;9;1M\x1b[<0;9;1m")
                shell.idle()
                self.assertEqual(shell.snapshot()[:3], expected)

    def test_keyboard_interleaved_with_replies_and_malformed_mouse(self):
        # Modified F3 has the same byte structure as a position report.
        with Shell(options=r"""bindkey $'\e[1;2R' backward-char""") as shell:
            shell.ready()
            shell.input("abcdef")
            shell.terminal.before_cursor_report = b"\x1b[1;2R" + "日".encode()
            shell.mouse(6, 1)
            self.assertEqual(shell.snapshot()[::3], (2, "a日bcdef"))
            shell.input("\x1b[<999;4;1M\x1b[<0;0;1M\x1b[<0;4;q")
            self.assertEqual(shell.snapshot()[::3], (3, "a日qbcdef"))

    def test_missing_cursor_report_fails_closed(self):
        with Shell(options="ZSH_MOUSE_DEBUG=true") as shell:
            shell.ready()
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.terminal.before_cursor_report = b""
            shell.send(b"\x1b[<0;6;1MZ")
            shell.wait(lambda: 1006 not in shell.terminal.modes)
            self.assertEqual(shell.snapshot()[::3], (7, "abcdefZ"))
            shell.input("\x15zsh-mouse status\r")
            self.assertIn("did not provide a usable cursor position", shell.terminal.text)

    def test_runtime_toggle_with_bracketed_paste_unset(self):
        with Shell(options="unset zle_bracketed_paste") as shell:
            shell.ready()
            shell.send(b"\x18\x14")
            shell.wait(lambda: 1006 not in shell.terminal.modes)
            self.assertNotIn(("h", 2004), shell.terminal.events)
            shell.send(b"\x18\x05")
            shell.ready()
            shell.input("print -r -- paste_parameter=${+zle_bracketed_paste}\r")
            self.assertIn("\r\npaste_parameter=0\r\n", shell.terminal.text)

    def test_vi_keymaps(self):
        with Shell(options="bindkey -v; KEYTIMEOUT=1") as shell:
            shell.ready()
            shell.input("abcdef")
            shell.mouse(6, 1)
            self.assertEqual(shell.snapshot()[0], 2)
            shell.input("\x1b")
            shell.mouse(8, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 4)
            shell.input("i!")
            self.assertEqual(shell.snapshot()[3], "abcd!ef")

    def test_existing_prefix_binding_and_hooks(self):
        options = """bindkey -M emacs $'\\e[<123' snapshot"""
        with Shell(options=options) as shell:
            shell.wait(lambda: "p> " in shell.terminal.text)
            shell.input("print -r -- COUNTS:$init_calls:$finish_calls; zsh-mouse status\r")
            self.assertIn("\r\nCOUNTS:1:1\r\n", shell.terminal.text)
            self.assertIn("a mouse key binding is already in use", shell.terminal.text)
            self.assertNotIn(("h", 1006), shell.terminal.events)
            start = len(shell.terminal.text)
            shell.input("\x1b[<123")
            self.assertIn("SNAP:0:0:0:", shell.terminal.text[start:])

    def test_late_mode_replies_do_not_enter_buffer(self):
        with Shell(respond=False) as shell:
            shell.wait(lambda: ("h", 2004) in shell.terminal.events)
            modes = (9, 1000, 1001, 1002, 1003, 1005, 1006, 1015, 1016)
            replies = "".join(f"\x1b[?{mode};2$y" for mode in modes)
            shell.input(replies + "retained")
            self.assertEqual(shell.snapshot()[3], "retained")

    def test_late_complete_cursor_frame_does_not_enter_buffer(self):
        with Shell() as shell:
            shell.ready()
            shell.input("abcdef")
            shell.terminal.respond = shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: 1006 not in shell.terminal.modes)
            shell.input("\x1b[?1006;1$y\x1b[1;10R\x1b[1;10R!")
            self.assertEqual(shell.snapshot()[::3], (7, "abcdef!"))

    def test_pixel_clicks_use_glyph_midpoint_after_size_change(self):
        with Shell(options="ZSH_MOUSE_MODE=report; setopt combiningchars") as shell:
            shell.terminal.cell_size = (20, 10)
            shell.terminal.defer_size = True
            shell.ready()
            self.assertIn(1016, shell.terminal.modes)
            self.assertNotIn(1006, shell.terminal.modes)
            shell.input("ae\u0301日z")

            def click(column, pixel_in_cell):
                x = (column - 1) * shell.terminal.cell_size[1] + pixel_in_cell
                y = (shell.terminal.y - 1) * shell.terminal.cell_size[0] + 1
                shell.mouse(x, y)
                return shell.snapshot()[0]

            self.assertEqual(click(4, 5), 0)
            self.assertEqual(click(4, 6), 1)
            self.assertEqual(click(5, 6), 3)
            self.assertEqual(click(6, 10), 3)
            self.assertEqual(click(7, 1), 4)
            shell.terminal.cell_size = (20, 16)
            self.assertEqual(click(4, 9), 1)
            shell.send(b"\x18\x0f")
            shell.wait(lambda: shell.eof)
            self.assertFalse(shell.terminal.modes & {1000, 1016})

    def test_native_mode_leaves_mouse_and_selection_to_terminal(self):
        for options in ("ZSH_MOUSE_MODE=native", "TERM_PROGRAM=ghostty; TERM_PROGRAM_VERSION=1.4.0; unset TMUX STY"):
            with self.subTest(options=options), Shell(options=options) as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                shell.input("zsh-mouse status\r")
                self.assertIn("terminal-managed clicks and selection", shell.terminal.text)
                self.assertNotIn("\x1b[?1006$p", shell.terminal.text)
                self.assertFalse(shell.terminal.modes & {1000, 1002, 1006, 1016})

    def test_zero_based_ghostty_pixel_reports(self):
        with Shell(options="ZSH_MOUSE_MODE=report; TERM_PROGRAM=ghostty") as shell:
            shell.terminal.cell_size = (20, 10)
            shell.ready()
            shell.input("ab")
            shell.mouse(34, 0)
            self.assertEqual(shell.snapshot()[0], 0)
            y = (shell.terminal.y - 1) * 20
            shell.mouse(35, y)
            self.assertEqual(shell.snapshot()[0], 1)
            shell.input("\x1b[<0;-1;0M")
            self.assertEqual(shell.snapshot()[3], "ab")

    def test_drag_selection_is_available_by_default_in_report_mode(self):
        with Shell(options="ZSH_MOUSE_MODE=report; unset ZSH_MOUSE_DRAG_SELECT") as shell:
            shell.ready(1002)
            shell.input("abcdef")
            shell.mouse(4, 1)
            shell.mouse(7, 1, button=32)
            shell.mouse(7, 1, release=True)
            self.assertEqual(shell.snapshot(), (3, 0, 1, "abcdef"))

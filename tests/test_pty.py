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
import subprocess
import tempfile
import termios
import time
import unicodedata
import unittest


ROOT = Path(__file__).resolve().parents[1]
CSI = re.compile(r"\x1b\[([\x20-\x3f]*)([\x40-\x7e])")
SNAPSHOT = re.compile(r"SNAP:(\d+):(\d+):(\d+):([^\r\n]*)\r?\n")
ZSH = os.environ.get("TEST_ZSH", "zsh")
VSCODE_NONCE = "00000000-abcd-4000-8000-000000000000"


class Terminal:
    """Interpret cursor motion and answer the queries emitted by the plugin."""

    def __init__(self, columns, rows, modes, respond):
        self.columns, self.rows = columns, rows
        self.x = self.y = 1
        self.wrap = False
        self.saved = (1, 1)
        self.modes = set(modes) | {25}
        self.respond = respond
        self.events = []
        self.pending = ""
        self.text = ""
        self.utf8 = codecs.getincrementaldecoder("utf-8")("replace")
        self.before_cursor_report = b""
        self.before_mode_reports = {}
        self.reports = True
        self.cursor_queries = []
        self.cursor_report_offset = (0, 0)
        self.visible_cursor_queries = []
        self.cursor_report_limit = None
        self.position_at_mouse_reset = None
        self.sync_supported = True
        self.unreported_modes = set()
        self.prompt_clicks = False
        self.semantic_input = False
        self.kitty_click_session = False
        self.kitty_editing = False
        self.user_var_editing = False
        self.vscode_editing = False
        self.shell_marks = []

    def native_clicks_active(self):
        if 16270 in self.modes:
            return not self.modes.intersection({6, 1000, 1002, 1003, 1006, 1049})
        return self.user_var_editing or self.vscode_editing or (self.prompt_clicks and self.semantic_input and
                                       (not self.kitty_click_session or self.kitty_editing))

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
                    if mode == 1006:
                        self.position_at_mouse_reset = (self.x, self.y)
                    self.modes.discard(mode)
        elif private and command == "p" and parameters.endswith("$"):
            if self.respond and n not in self.unreported_modes:
                if n == 2026 and not self.sync_supported:
                    status = 0
                else:
                    status = 1 if n in self.modes else 2
                before_report = self.before_mode_reports.pop(n, b"")
                return before_report + f"\x1b[?{n};{status}$y".encode()
        elif command == "n" and n == 6:
            self.cursor_queries.append((self.x, self.y))
            if 25 in self.modes and 2026 not in self.modes:
                self.visible_cursor_queries.append((self.x, self.y))
            if self.reports and (self.cursor_report_limit is None or
                                 len(self.cursor_queries) <= self.cursor_report_limit):
                key, self.before_cursor_report = self.before_cursor_report, b""
                dx, dy = self.cursor_report_offset
                return key + f"\x1b[{self.y - dy};{self.x - dx}R".encode()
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
                        sequence = self.pending[i + 2 : i + 2 + end.start()].split(";")
                        if len(sequence) > 1 and sequence[0] == "133":
                            self.shell_marks.append((";".join(sequence[1:]), self.x, self.y))
                            if sequence[1] in ("A", "N"):
                                self.prompt_clicks = "click_events=1" in sequence
                                self.kitty_click_session = "click_session=1" in sequence
                                self.semantic_input = True
                            elif sequence[1] == "B":
                                self.semantic_input = True
                                if sequence[2:] in (["click_events=0"], ["click_events=1"]):
                                    self.kitty_editing = sequence[2] == "click_events=1"
                            elif sequence[1] in ("C", "D"):
                                self.semantic_input = False
                                if sequence[1] == "C":
                                    self.kitty_editing = False
                        elif sequence == ["1337", "SetUserVar=zsh_mouse_active=MQ=="]:
                            self.user_var_editing = True
                        elif sequence == ["1337", "SetUserVar=zsh_mouse_active=MA=="]:
                            self.user_var_editing = False
                        elif sequence[:3] == ["633", "ZshMouse", VSCODE_NONCE] and sequence[3:] in (["0"], ["1"]):
                            self.vscode_editing = sequence[3] == "1"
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
    def __init__(self, columns=40, rows=12, modes=(), respond=True, options="", term="xterm-256color"):
        self.terminal = Terminal(columns, rows, modes, respond)
        self.directory = tempfile.TemporaryDirectory()
        rc = Path(self.directory.name) / ".zshrc"
        terminfo = None
        if term in ("xterm-kitty", "zsh-mouse-no-up"):
            terminfo = Path(self.directory.name) / "terminfo"
            source = Path(self.directory.name) / "test.terminfo"
            overrides = "cuu1@, cuu@, " if term == "zsh-mouse-no-up" else ""
            source.write_text(f"{term}|zsh-mouse test terminal,\n\t{overrides}use=xterm-256color,\n")
            subprocess.run(["tic", "-o", terminfo, source], check=True)
        rc.write_text(
            """
bindkey -e
ZSH_MOUSE_BACKEND=sgr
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
                environment = dict(os.environ, TERM=term, LC_ALL="en_US.UTF-8",
                                   ZDOTDIR=self.directory.name, PLUGIN=str(ROOT / "zsh-mouse.plugin.zsh"))
                if terminfo:
                    environment["TERMINFO"] = str(terminfo)
                environment.pop("COLUMNS", None)
                environment.pop("LINES", None)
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

    def native_click(self, x, y):
        if self.terminal.native_clicks_active():
            self.mouse(x, y)
            return True
        return False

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
    ghostty = "ZSH_MOUSE_BACKEND=auto; TERM_PROGRAM=ghostty; TERM_PROGRAM_VERSION=1.4.0; unset TMUX STY"
    kitty = "ZSH_MOUSE_BACKEND=auto; KITTY_WINDOW_ID=1; unset TERM_PROGRAM TMUX STY"
    kitty_gated = kitty + "; KITTY_ZSH_MOUSE=1"
    wezterm = "ZSH_MOUSE_BACKEND=auto; TERM_PROGRAM=WezTerm; WEZTERM_PANE=0; WEZTERM_ZSH_MOUSE=1; unset TMUX STY"
    alacritty = "ZSH_MOUSE_BACKEND=auto; ALACRITTY_WINDOW_ID=1; ALACRITTY_ZSH_MOUSE=1; unset TERM_PROGRAM TMUX STY"
    iterm2 = "ZSH_MOUSE_BACKEND=auto; TERM_PROGRAM=iTerm.app; ITERM_SESSION_ID=w0t0p0:test; ITERM_ZSH_MOUSE=1; unset TMUX STY SSH_TTY"
    vscode = f"ZSH_MOUSE_BACKEND=auto; TERM_PROGRAM=vscode; VSCODE_ZSH_MOUSE_NONCE={VSCODE_NONCE}; unset TMUX STY SSH_TTY"

    def test_status_reports_the_last_active_backend_after_accepting_the_line(self):
        for options, expected in ((self.ghostty, "native (ghostty)"), ("", "SGR mouse reporting")):
            with self.subTest(backend=expected), Shell(options=options) as shell:
                if options:
                    shell.wait(shell.terminal.native_clicks_active)
                else:
                    shell.ready()
                shell.input("zsh-mouse status\r")
                shell.wait(lambda: f"Last active backend: {expected}\r\n" in shell.terminal.text)

    def test_queued_mouse_report_finishes_after_the_event_deadline(self):
        option = r"""
expire_next_mouse_read() {
    functions -c _zsh_mouse_read_byte _test_original_mouse_read_byte
    _zsh_mouse_read_byte() {
        if (( _test_expire_mouse_read )); then
            deadline=0
            _test_expire_mouse_read=0
        fi
        _test_original_mouse_read_byte "$@"
    }
    typeset -gi _test_expire_mouse_read=1
}
zle -N expire_next_mouse_read
bindkey '^X^F' expire_next_mouse_read
"""
        with Shell(options=self.ghostty + option) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.input("abcdef\x18\x06")
            shell.mouse(6, shell.terminal.y)
            shell.wait(lambda: shell.terminal.x == 6)
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))

    def test_native_click_moves_zle_without_capturing_terminal_mouse(self):
        with Shell(options=self.ghostty + "; RPROMPT=right") as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.input("abcdef")
            self.assertTrue(shell.native_click(6, 1))
            self.assertTrue(shell.native_click(8, 1))
            self.assertTrue(shell.native_click(10, 1))
            self.assertEqual(shell.snapshot(), (6, 0, 0, "abcdef"))
            y = shell.terminal.y
            shell.native_click(37, y)
            shell.native_click(2, y)
            self.assertEqual(shell.snapshot()[0], 6)
            self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})

    def test_native_preserves_existing_osc_133_prompt_metadata(self):
        options = self.ghostty + r"""
PROMPT=$'%{\e]133;A;cl=line;aid=example\e\\%}p> %{\e]133;B\a%}'
"""
        with Shell(options=options) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            self.assertIn("\x1b]133;A;click_events=1;cl=line;aid=example\x1b\\", shell.terminal.text)
            self.assertEqual(shell.terminal.text.count("\x1b]133;B\x07"), 1)
            shell.paste("a日本\nabc")
            shell.native_click(2, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 5)

    def test_native_resumes_when_a_late_hook_replaces_the_prompt(self):
        for prompt in ("%m%# ", "$(_render_test_prompt)"):
            with self.subTest(prompt=prompt), Shell(options=self.ghostty) as shell:
                terminal = shell.terminal
                shell.wait(terminal.native_clicks_active)
                prior_marks = len(terminal.shell_marks)
                shell.input(f"setopt promptsubst; _render_test_prompt() {{ print -rn -- 'late> '; }}; "
                            f"_late_prompt() {{ PROMPT='{prompt}'; }}; add-zsh-hook precmd _late_prompt\r")
                shell.wait(lambda: len(terminal.shell_marks) > prior_marks and terminal.native_clicks_active())
                if "$(" in prompt:
                    self.assertIn("\x1b]133;A;click_events=1\x07late> \x1b]133;B\x07", terminal.text)
                x, y = terminal.x, terminal.y
                shell.input("abcdef")
                self.assertTrue(shell.native_click(x + 2, y))
                shell.wait(lambda: (terminal.x, terminal.y) == (x + 2, y))
                self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
                self.assertFalse(terminal.modes & {1000, 1002, 1003, 1006})

    def test_native_prompt_ends_before_input_to_external_program(self):
        with Shell(options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.send("sh -c 'printf READY\\\\n; read line; printf GOT:%s\\\\n \"$line\"'\r")
            shell.wait(lambda: "\r\nREADY\r\n" in shell.terminal.text)
            self.assertFalse(shell.native_click(4, shell.terminal.y))
            shell.send("text\r")
            shell.wait(lambda: "\r\nGOT:text\r\n" in shell.terminal.text)
            shell.wait(lambda: shell.terminal.semantic_input)
            self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})

    def test_ghostty_ends_native_edit_on_the_same_row_and_reopens_on_enable(self):
        with Shell(options=self.ghostty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            first_row = terminal.y
            shell.input("abcdef\x18\x14")
            shell.wait(lambda: not terminal.native_clicks_active())
            self.assertEqual(terminal.shell_marks[-1][0], "D")
            self.assertEqual(terminal.shell_marks[-1][2], first_row)
            self.assertFalse(shell.native_click(6, first_row))
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
            shell.input(b"\x18\x05")
            shell.wait(terminal.native_clicks_active)
            self.assertTrue(shell.native_click(6, terminal.y))
            shell.wait(lambda: terminal.x == 6)
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
            shell.input(b"\x18\x0f")
            shell.wait(lambda: shell.eof)
            self.assertFalse(terminal.native_clicks_active())
            self.assertEqual(terminal.shell_marks[-1][0], "D")

    def test_native_click_waits_for_a_delayed_position_report(self):
        with Shell(options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
            x, y = shell.terminal.cursor_queries[0]
            time.sleep(0.14)
            shell.send(f"\x1b[{y};{x}R" * 2)
            shell.idle()
            self.assertEqual(shell.snapshot()[0], 2)
            self.assertEqual(len(shell.terminal.cursor_queries), 2)

    def test_native_click_yields_to_newer_keyboard_input(self):
        with Shell(options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.input("abcdef")
            shell.terminal.before_cursor_report = b"!"
            self.assertTrue(shell.native_click(6, 1))
            self.assertEqual(shell.snapshot()[::3], (7, "abcdef!"))

    def test_terminal_geometry_mode_blocks_misdirected_clicks(self):
        prompt = r"; PROMPT=$'header\nheader\np> '"
        for backend in ("sgr", "native"):
            options = ("ZSH_MOUSE_BACKEND=sgr" if backend == "sgr" else self.ghostty) + prompt
            with self.subTest(backend=backend), Shell(options=options) as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                shell.input("abcdef")
                for mode, offset in ((6, (0, 1)), (69, (2, 0))):
                    shell.terminal.modes.add(mode)
                    shell.terminal.cursor_report_offset = offset
                    before_events = len(shell.terminal.events)
                    shell.mouse(6, shell.terminal.y - offset[1])
                    self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
                    self.assertFalse(any(action == "l" and value in (6, 69)
                                         for action, value in shell.terminal.events[before_events:]))
                    shell.terminal.modes.remove(mode)
                    shell.terminal.cursor_report_offset = (0, 0)
                shell.mouse(6, shell.terminal.y)
                self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))

    def test_native_retry_requires_fresh_terminal_geometry(self):
        with Shell(options=self.ghostty + "; ZSH_MOUSE_DEBUG=true") as shell:
            shell.wait(lambda: shell.terminal.semantic_input and ("h", 2004) in shell.terminal.events)
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
            shell.terminal.unreported_modes.add(6)
            shell.terminal.reports = True
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 4)
            shell.idle()
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
            self.assertTrue(shell.terminal.semantic_input)
            shell.terminal.unreported_modes.remove(6)
            self.assertTrue(shell.native_click(6, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
            shell.input("\x05\x15zsh-mouse status\r")
            self.assertIn("terminal did not confirm cursor coordinate modes", shell.terminal.text)

    def test_native_click_retries_a_missing_position_report(self):
        with Shell(options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
            shell.terminal.reports = True
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 4)
            shell.idle()
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
            self.assertTrue(shell.terminal.semantic_input)

    def test_sgr_click_retries_a_missing_position_report(self):
        for tracking in (1000, 1002):
            options = f"ZSH_MOUSE_DRAG_SELECT={str(tracking == 1002).lower()}"
            with self.subTest(tracking=tracking), Shell(options=options) as shell:
                shell.ready(tracking)
                shell.input("abcdef")
                shell.terminal.reports = False
                shell.send(b"\x1b[<0;6;1M")
                shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
                shell.terminal.reports = True
                shell.wait(lambda: len(shell.terminal.cursor_queries) == 4)
                shell.idle()
                self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
                self.assertTrue({tracking, 1006} <= shell.terminal.modes)

    def test_sgr_retry_leaves_new_keyboard_input_at_the_original_offset(self):
        with Shell() as shell:
            shell.ready()
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
            shell.terminal.before_mode_reports[1000] = b"\x1b[1;8R" * 2
            shell.terminal.before_cursor_report = b"!?"
            shell.terminal.reports = True
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 4)
            shell.idle()
            self.assertEqual(shell.snapshot()[::3], (8, "abcdef!?"))
            shell.mouse(6, shell.terminal.y)
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef!?"))

    def test_native_retry_ignores_stale_positions_and_keeps_keys(self):
        for marker_received, key in ((True, b""), (False, b""), (True, b"!"), (False, b"!")):
            with self.subTest(marker_received=marker_received, key=key), Shell(options=self.ghostty) as shell:
                shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
                shell.input("abcdef")
                shell.terminal.reports = False
                if not marker_received:
                    shell.terminal.unreported_modes.add(1006)
                shell.send(b"\x1b[<0;6;1M")
                shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
                late_marker = b"" if marker_received else b"\x1b[?1006;2$y"
                shell.terminal.before_mode_reports[1000] = late_marker + b"\x1b[1;8R" * 2
                shell.terminal.before_cursor_report = key
                shell.terminal.reports = True
                shell.wait(lambda: len(shell.terminal.cursor_queries) == 4)
                shell.idle()
                expected = (7, "abcdef!") if key else (2, "abcdef")
                self.assertEqual(shell.snapshot()[::3], expected)
                shell.terminal.unreported_modes.discard(1006)
                self.assertTrue(shell.native_click(6, shell.terminal.y))
                self.assertEqual(shell.snapshot()[::3], (2, expected[1]))

    def test_native_retries_origin_probe_with_caret_restored(self):
        with Shell(options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.input("a日本bc")
            original_position = (shell.terminal.x, shell.terminal.y)
            shell.terminal.cursor_report_limit = 2
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 4 and
                       (shell.terminal.x, shell.terminal.y) == original_position and
                       2026 not in shell.terminal.modes)
            shell.terminal.cursor_report_limit = None
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 6)
            shell.idle()
            self.assertEqual(shell.terminal.cursor_queries[2:], [(4, 1)] * 4)
            self.assertEqual(shell.terminal.visible_cursor_queries, [original_position] * 2)
            self.assertNotIn(2026, shell.terminal.modes)
            self.assertEqual(shell.snapshot()[::3], (1, "a日本bc"))

    def test_native_timeout_cancels_retry_with_queued_paste(self):
        with Shell(options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
            shell.send(b"\x1b[200~paste\x1b[201~")
            self.assertEqual(shell.snapshot()[::3], (11, "abcdefpaste"))
            self.assertEqual(len(shell.terminal.cursor_queries), 2)
            self.assertTrue(shell.terminal.native_clicks_active())
            shell.terminal.reports = True
            self.assertTrue(shell.native_click(6, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (2, "abcdefpaste"))

    def test_queued_paste_is_handled_without_querying_the_terminal(self):
        for options in ("", self.ghostty):
            with self.subTest(options=options), Shell(options=options) as shell:
                terminal = shell.terminal
                shell.wait(lambda: ("h", 2004) in terminal.events)
                if not options:
                    shell.ready()
                shell.input("abcdef")
                paste = "日" * 230 + "\n\t日本語"
                shell.send(f"\x1b[<0;6;1M\x1b[200~{paste}\x1b[201~")
                expected = ("abcdef" + paste).replace("\n", r"\n").replace("\t", r"\t")
                self.assertEqual(shell.snapshot()[::3], (len("abcdef" + paste), expected))
                self.assertEqual(terminal.cursor_queries, [])
                self.assertIn(2004, terminal.modes)

    def test_native_retry_is_cancelled_if_the_terminal_resizes(self):
        with Shell(options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: len(shell.terminal.cursor_queries) == 2)
            shell.resize(20, 10)
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
            self.assertEqual(len(shell.terminal.cursor_queries), 2)
            self.assertTrue(shell.terminal.native_clicks_active())
            shell.terminal.reports = True
            self.assertTrue(shell.native_click(7, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (3, "abcdef"))

    def test_late_retry_frame_stays_out_of_input(self):
        binding = r"""
insert_bang() { LBUFFER+='!'; }
zle -N insert_bang
bindkey $'\e[1;2R' insert_bang
"""
        for options, mode_state in (("", 1), (self.ghostty, 2)):
            with self.subTest(mode_state=mode_state), Shell(options=options + binding) as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                shell.input("abcdef")
                shell.terminal.respond = shell.terminal.reports = False
                shell.send(b"\x1b[<0;6;1M")
                if options:
                    shell.wait(lambda: len(shell.terminal.cursor_queries) == 4)
                    self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
                else:
                    shell.wait(lambda: 1006 not in shell.terminal.modes)
                self.assertEqual(len(shell.terminal.cursor_queries), 4)
                markers = f"\x1b[?1006;{mode_state}$y\x1b[?1000;{mode_state}$y".encode()
                position = b"\x1b[1;10R" * 2
                keys = b"\x1b[1;2R" * 2 + b"!"
                shell.input(markers + position + keys)
                self.assertEqual(shell.snapshot()[::3], (9, "abcdef!!!"))

    def test_native_reacquires_position_in_the_same_edit_after_two_lost_reports(self):
        with Shell(options=self.ghostty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.input("abcdef")
            terminal.respond = terminal.reports = False
            shell.send(b"\x1b[<0;4;1M")
            shell.wait(lambda: len(terminal.cursor_queries) == 4)
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
            self.assertTrue(terminal.native_clicks_active())

            row = terminal.y
            terminal.before_mode_reports[7] = (
                b"\x1b[?1006;2$y\x1b[?6;2$y\x1b[?69;2$y" + f"\x1b[{row};5R".encode() * 2 +
                b"\x1b[?1000;2$y\x1b[?6;2$y\x1b[?69;2$y" + f"\x1b[{row};7R".encode() * 2
            )
            terminal.respond = terminal.reports = True
            self.assertTrue(shell.native_click(8, row))
            shell.wait(lambda: terminal.x == 8)
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (5, "abcdXef"))
            self.assertEqual(len(terminal.cursor_queries), 6)

    def test_native_failed_resynchronization_does_not_send_another_position_probe(self):
        with Shell(options=self.ghostty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.input("abcdef")
            terminal.reports = False
            shell.send(b"\x1b[<0;4;1M")
            shell.wait(lambda: len(terminal.cursor_queries) == 4)
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))

            terminal.unreported_modes.add(7)
            self.assertTrue(shell.native_click(8, terminal.y))
            shell.wait(lambda: not terminal.native_clicks_active())
            self.assertEqual(len(terminal.cursor_queries), 4)
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))

    def test_native_resynchronization_preserves_keys_and_cancels_the_click(self):
        binding = r"""
insert_bang() { LBUFFER+='!'; }
zle -N insert_bang
bindkey $'\e[1;2R' insert_bang
"""
        with Shell(options=self.ghostty + binding) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.input("abcdef")
            terminal.respond = terminal.reports = False
            shell.send(b"\x1b[<0;4;1M")
            shell.wait(lambda: len(terminal.cursor_queries) == 4)
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))

            row = terminal.y
            position = f"\x1b[{row};5R".encode()
            terminal.before_mode_reports[7] = (
                b"\x1b[?1006;2$y" + position + b"X" + position + b"\x1b[1;2R"
            )
            terminal.respond = terminal.reports = True
            self.assertTrue(shell.native_click(8, row))
            self.assertEqual(shell.snapshot()[::3], (8, "abcdefX!"))
            self.assertEqual(len(terminal.cursor_queries), 4)
            self.assertTrue(shell.native_click(6, terminal.y))
            self.assertEqual(shell.snapshot()[::3], (2, "abcdefX!"))

    def test_native_resynchronization_stops_if_fresh_position_reports_are_still_missing(self):
        with Shell(options=self.ghostty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.input("abcdef")
            terminal.reports = False
            shell.send(b"\x1b[<0;4;1M")
            shell.wait(lambda: len(terminal.cursor_queries) == 4)
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))

            self.assertTrue(shell.native_click(8, terminal.y))
            shell.wait(lambda: not terminal.native_clicks_active())
            self.assertEqual(len(terminal.cursor_queries), 8)
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))

    def test_prompt_hooks_called_by_a_widget_keep_editing_active(self):
        refresh = r"""
theme_refresh() {
    PROMPT='longer> '
    local hook
    for hook in "${precmd_functions[@]}"; do "$hook"; done
    zle reset-prompt
}
zle -N theme_refresh
bindkey '^X^W' theme_refresh
"""
        for backend in ("native", "sgr"):
            options = self.ghostty if backend == "native" else ""
            with self.subTest(backend=backend), Shell(options=options + refresh) as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                shell.input("abcdef\x18\x17")
                shell.wait(lambda: "longer> " in shell.terminal.text)
                shell.mouse(11, shell.terminal.y)
                shell.wait(lambda: shell.terminal.x == 11)
                self.assertEqual(shell.snapshot()[0], 2)

    def test_kitty_ends_prompt_on_the_command_output_row(self):
        for options in (self.kitty, self.kitty_gated):
            with self.subTest(gated=options == self.kitty_gated), Shell(options=options, term="xterm-kitty") as shell:
                shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
                prompt_row = shell.terminal.y
                shell.input("abcdef")
                self.assertTrue(shell.native_click(6, prompt_row))
                shell.wait(lambda: shell.terminal.x == 6)
                self.assertEqual(shell.snapshot()[0], 2)
                prompt_row = shell.terminal.y
                start = len(shell.terminal.shell_marks)
                shell.input("\x05\x15sh -c 'printf READY\\\\n; read line'\r")
                shell.wait(lambda: "\x1b]133;C\x07READY\r\n" in shell.terminal.text)
                marks = shell.terminal.shell_marks[start:]
                self.assertIn(("C", 1, prompt_row + 1), marks)
                if options == self.kitty_gated:
                    self.assertEqual([mark for mark, _, _ in marks], ["B;click_events=0", "C"])
                self.assertFalse(shell.native_click(4, shell.terminal.y))
                self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})

    def test_kitty_preserves_bundled_preexec_metadata_after_prompt_reorder(self):
        integration = r"""
autoload -Uz add-zsh-hook
_ksi_precmd() {
    precmd_functions=(${precmd_functions:#_ksi_precmd} _ksi_precmd)
    PS1=$'%{\e]133;A\a%}'$PS1
}
_ksi_preexec() {
    PS1=${PS1//$'%{\e]133;A\a%}'}
    print -rn -u 2 -- $'\e]133;C;cmdline=%q:;stock=1\a'
}
add-zsh-hook precmd _ksi_precmd
add-zsh-hook preexec _ksi_preexec
"""
        for options in (self.kitty, self.kitty_gated):
            with self.subTest(gated=options == self.kitty_gated), Shell(options=options + integration, term="xterm-kitty") as shell:
                shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
                shell.input(":\r")
                shell.wait(lambda: shell.terminal.semantic_input)
                shell.input("abcdef")
                self.assertTrue(shell.native_click(6, shell.terminal.y))
                self.assertEqual(shell.snapshot()[0], 2)
                output_marks = [mark for mark, _, _ in shell.terminal.shell_marks if mark.startswith("C")]
                self.assertEqual(output_marks, ["C;cmdline=%q:;stock=1"])

    def test_kitty_closes_native_clicks_on_disable_interrupt_and_widget_exit(self):
        with Shell(options=self.kitty_gated, term="xterm-kitty") as shell:
            shell.wait(lambda: ("h", 2004) in shell.terminal.events)
            self.assertTrue(shell.terminal.kitty_click_session)
            self.assertTrue(shell.terminal.kitty_editing)
            shell.input("abcdef\x18\x14")
            self.assertFalse(shell.native_click(6, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
            self.assertFalse(any(mark.startswith("C") for mark, _, _ in shell.terminal.shell_marks))
            shell.input(b"\x18\x05")
            shell.wait(shell.terminal.native_clicks_active)
            self.assertTrue(shell.native_click(6, shell.terminal.y))
            shell.wait(lambda: shell.terminal.x == 6)
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
            start = len(shell.terminal.shell_marks)
            shell.input(b"\x03")
            shell.wait(lambda: len(shell.terminal.shell_marks) > start and shell.terminal.native_clicks_active())
            marks = [mark for mark, _, _ in shell.terminal.shell_marks[start:]]
            self.assertEqual([m for m in marks if m.startswith("B")], ["B;click_events=0", "B;click_events=1"])
            self.assertTrue(shell.terminal.kitty_editing)
            shell.send(b"\x18\x0f")
            shell.wait(lambda: shell.eof)
            self.assertFalse(shell.terminal.kitty_editing)
            self.assertEqual(shell.terminal.shell_marks[-1][0], "B;click_events=0")

    def test_wezterm_requires_the_terminal_patch(self):
        with Shell(options=self.wezterm + "; unset WEZTERM_ZSH_MOUSE") as shell:
            shell.wait(lambda: ("h", 2004) in shell.terminal.events)
            self.assertFalse(shell.native_click(4, shell.terminal.y))
            shell.input("zsh-mouse status\r")
            self.assertIn("native prompt clicks are unavailable", shell.terminal.text)
            self.assertNotIn("SetUserVar=zsh_mouse_active", shell.terminal.text)

    def test_wezterm_moves_zle_and_closes_the_session_for_an_external_command(self):
        with Shell(options=self.wezterm) as shell:
            shell.wait(lambda: shell.terminal.user_var_editing)
            shell.paste("abc\na日本")
            self.assertTrue(shell.native_click(3, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (5, r"abc\na日本"))
            shell.input("\x05\x15sh -c 'printf READY\\\\n; read line; printf GOT:%s\\\\n \"$line\"'\r")
            shell.wait(lambda: "\r\nREADY\r\n" in shell.terminal.text)
            self.assertFalse(shell.native_click(4, shell.terminal.y))
            shell.input("text\r")
            shell.wait(lambda: "\r\nGOT:text\r\n" in shell.terminal.text and shell.terminal.user_var_editing)
            shell.input("exit\r")
            shell.wait(lambda: shell.eof)
            self.assertFalse(shell.terminal.user_var_editing)
            self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})
            self.assertEqual(shell.terminal.shell_marks, [])

    def test_wezterm_enable_disable_interrupt_and_resume(self):
        with Shell(options=self.wezterm) as shell:
            shell.wait(lambda: shell.terminal.user_var_editing)
            shell.input("abcdef\x18\x14")
            self.assertFalse(shell.native_click(6, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
            shell.input(b"\x18\x05")
            self.assertTrue(shell.native_click(6, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
            closed = "SetUserVar=zsh_mouse_active=MA=="
            before_interrupt = shell.terminal.text.count(closed)
            shell.input(b"\x03")
            self.assertGreater(shell.terminal.text.count(closed), before_interrupt)
            self.assertTrue(shell.terminal.user_var_editing)
            self.assertEqual(shell.snapshot()[::3], (0, ""))

    def test_alacritty_capability_and_edit_lifecycle(self):
        for override in ("unset ALACRITTY_ZSH_MOUSE", "TMUX=test"):
            with self.subTest(override=override), Shell(options=f"{self.alacritty}; {override}") as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                self.assertFalse(shell.native_click(6, shell.terminal.y))
                self.assertNotIn(("h", 16270), shell.terminal.events)

        with Shell(options=self.alacritty) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.input("abcdef\x18\x14")
            shell.wait(lambda: not shell.terminal.native_clicks_active())
            self.assertFalse(shell.native_click(6, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (6, "abcdef"))
            shell.input(b"\x18\x05")
            shell.wait(shell.terminal.native_clicks_active)
            self.assertTrue(shell.native_click(6, shell.terminal.y))
            shell.wait(lambda: shell.terminal.x == 6)
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
            reset_count = shell.terminal.events.count(("l", 16270))
            shell.input(b"\x03")
            shell.wait(lambda: shell.terminal.events.count(("l", 16270)) > reset_count and
                       shell.terminal.native_clicks_active())
            self.assertGreater(shell.terminal.events.count(("l", 16270)), reset_count)
            self.assertEqual(shell.snapshot()[::3], (0, ""))

            shell.input("sh -c 'echo APP_READY; read line; echo GOT:$line'\r")
            shell.wait(lambda: "\r\nAPP_READY\r\n" in shell.terminal.text)
            self.assertFalse(shell.native_click(6, shell.terminal.y))
            shell.input("text\r")
            shell.wait(lambda: "\r\nGOT:text\r\n" in shell.terminal.text and
                       shell.terminal.native_clicks_active())
            shell.input("exit\r")
            shell.wait(lambda: shell.eof)
            self.assertNotIn(16270, shell.terminal.modes)
            self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})
            self.assertFalse(shell.terminal.shell_marks)

    def test_alacritty_ordered_printable_input_follows_a_completed_click(self):
        with Shell(options=self.alacritty) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.input("abcdef")
            terminal = shell.terminal
            shell.input(f"\x1b[<0;6;{terminal.y};{terminal.x};{terminal.y}M日")
            self.assertEqual(shell.snapshot()[::3], (3, "ab日cdef"))

    def test_ordered_click_cannot_reuse_stale_geometry_or_another_backend(self):
        for options in (self.alacritty, self.ghostty, ""):
            with self.subTest(options=options), Shell(options=options) as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                shell.input("abcdef")
                terminal = shell.terminal
                cursor = terminal.x - 1 if options == self.alacritty else terminal.x
                shell.input(f"\x1b[<0;6;{terminal.y};{cursor};{terminal.y}MX")
                self.assertEqual(shell.snapshot()[::3], (7, "abcdefX"))

    def test_alacritty_ordered_click_yields_to_queued_paste(self):
        with Shell(options=self.alacritty) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.input("abcdef")
            terminal = shell.terminal
            shell.input(f"\x1b[<0;6;{terminal.y};{terminal.x};{terminal.y}M\x1b[200~text\x1b[201~")
            self.assertEqual(shell.snapshot()[::3], (10, "abcdeftext"))

    def test_iterm2_requires_a_direct_session_with_prompt_click_support(self):
        for override in ("unset ITERM_ZSH_MOUSE", "unset ITERM_SESSION_ID", "SSH_TTY=/dev/pts/1", "TMUX=test"):
            with self.subTest(override=override), Shell(options=f"{self.iterm2}; {override}") as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                self.assertFalse(shell.terminal.native_clicks_active())
                self.assertNotIn("SetUserVar=zsh_mouse_active", shell.terminal.text)

    def test_iterm2_zle_caret_and_edit_session_lifecycle(self):
        with Shell(columns=16, options=self.iterm2) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.paste("abcdefghijklmnop")
            self.assertTrue(shell.native_click(3, shell.terminal.y))
            shell.wait(lambda: shell.terminal.x == 3)
            self.assertEqual(shell.snapshot()[::3], (15, "abcdefghijklmnop"))
            shell.input(b"\x18\x14")
            shell.wait(lambda: not shell.terminal.native_clicks_active())
            self.assertFalse(shell.native_click(1, shell.terminal.y))
            shell.input(b"\x18\x05")
            shell.wait(shell.terminal.native_clicks_active)
            closed = "SetUserVar=zsh_mouse_active=MA=="
            before = shell.terminal.text.count(closed)
            shell.input(b"\x03")
            shell.wait(lambda: shell.terminal.text.count(closed) > before and shell.terminal.native_clicks_active())
            shell.input("sh -c 'echo APP_READY; read line; echo GOT:$line'\r")
            shell.wait(lambda: "\r\nAPP_READY\r\n" in shell.terminal.text)
            self.assertFalse(shell.native_click(4, shell.terminal.y))
            shell.input("text\r")
            shell.wait(lambda: "\r\nGOT:text\r\n" in shell.terminal.text and shell.terminal.native_clicks_active())
            shell.input(b"\x18\x0f")
            shell.wait(lambda: shell.eof)
            self.assertFalse(shell.terminal.native_clicks_active())
            self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})
            self.assertFalse(shell.terminal.shell_marks)

    def test_vscode_requires_a_valid_local_capability(self):
        for override in ("unset VSCODE_ZSH_MOUSE_NONCE", "VSCODE_ZSH_MOUSE_NONCE=invalid",
                         "SSH_TTY=/dev/pts/1", "TMUX=test"):
            with self.subTest(override=override), Shell(options=f"{self.vscode}; {override}") as shell:
                shell.wait(lambda: ("h", 2004) in shell.terminal.events)
                self.assertFalse(shell.native_click(6, shell.terminal.y))
                self.assertNotIn("633;ZshMouse", shell.terminal.text)

    def test_vscode_zle_caret_and_edit_session_lifecycle(self):
        with Shell(options=self.vscode) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.paste("abc\na日本")
            self.assertTrue(shell.native_click(3, shell.terminal.y))
            self.assertEqual(shell.snapshot()[::3], (5, r"abc\na日本"))
            shell.input(b"\x18\x14")
            shell.wait(lambda: not shell.terminal.native_clicks_active())
            self.assertFalse(shell.native_click(1, shell.terminal.y))
            shell.input(b"\x18\x05")
            shell.wait(shell.terminal.native_clicks_active)
            closed = f"633;ZshMouse;{VSCODE_NONCE};0"
            before = shell.terminal.text.count(closed)
            shell.input(b"\x03")
            shell.wait(lambda: shell.terminal.text.count(closed) > before and shell.terminal.native_clicks_active())
            shell.input("sh -c 'echo APP_READY; read line; echo GOT:$line'\r")
            shell.wait(lambda: "\r\nAPP_READY\r\n" in shell.terminal.text)
            self.assertFalse(shell.native_click(4, shell.terminal.y))
            shell.input("text\r")
            shell.wait(lambda: "\r\nGOT:text\r\n" in shell.terminal.text and shell.terminal.native_clicks_active())
            shell.input(b"\x18\x0f")
            shell.wait(lambda: shell.eof)
            self.assertFalse(shell.terminal.native_clicks_active())
            self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})
            self.assertFalse(shell.terminal.shell_marks)

    def test_widget_can_yield_native_clicks_to_an_inline_application(self):
        widgets = r"""
test_inline_app() {
    command sh -c 'printf "APP_READY\n"; IFS= read -r answer; printf "ANSWER:%s\n" "$answer"' 0<&2
}
test_widget_wrapper() { zsh-mouse-run-widget test_inline_app; }
zle -N test_inline_app
zle -N test_widget_wrapper
bindkey '^X^F' test_widget_wrapper
"""
        cases = ((self.kitty, "xterm-kitty"), (self.kitty_gated, "xterm-kitty"),
                 (self.wezterm, "xterm-256color"), (self.alacritty, "xterm-256color"),
                 (self.iterm2, "xterm-256color"), (self.vscode, "xterm-256color"))
        for options, term in cases:
            with self.subTest(options=options), Shell(options=options + widgets, term=term) as shell:
                shell.wait(lambda: shell.terminal.native_clicks_active() and
                           ("h", 2004) in shell.terminal.events)
                shell.input("abcdef")
                prompt_row = shell.terminal.y
                self.assertTrue(shell.native_click(6, prompt_row))
                shell.wait(lambda: shell.terminal.x == 6)
                shell.send(b"\x18\x06")
                shell.wait(lambda: "APP_READY\r\n" in shell.terminal.text)
                if options == self.kitty:
                    self.assertIn(("C", 1, prompt_row + 1), shell.terminal.shell_marks)
                elif options == self.kitty_gated:
                    self.assertFalse(any(mark.startswith("C") for mark, _, _ in shell.terminal.shell_marks))
                self.assertFalse(shell.native_click(4, shell.terminal.y))
                shell.send("input\n")
                shell.wait(lambda: "ANSWER:input\r\n" in shell.terminal.text and
                           shell.terminal.native_clicks_active())
                self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))
                self.assertTrue(shell.native_click(8, shell.terminal.y))
                shell.wait(lambda: shell.terminal.x == 8)
                self.assertEqual(shell.snapshot()[0], 4)

    def test_auto_preserves_selection_on_an_unknown_terminal(self):
        with Shell(options="ZSH_MOUSE_BACKEND=auto; unset TERM_PROGRAM") as shell:
            shell.wait(lambda: ("h", 2004) in shell.terminal.events)
            shell.input("zsh-mouse status\r")
            self.assertIn("native prompt clicks are unavailable", shell.terminal.text)
            self.assertNotIn("\x1b[?1006$p", shell.terminal.text)
            self.assertFalse(shell.terminal.modes & {1000, 1002, 1003, 1006})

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

    def test_clicks_on_both_sides_of_escaped_emoji_codepoints(self):
        cases = (("👩\u200d💻", ("<200d>",), 17), ("1\ufe0f\u20e3", ("<fe0f>", "<20e3>"), 20))
        for sequence, rendered, next_column in cases:
            with self.subTest(sequence=sequence), Shell(options="unsetopt combiningchars") as shell:
                shell.ready()
                buffer = "abc" + sequence + "def"
                shell.paste(buffer)
                for escape in rendered:
                    self.assertIn(escape, shell.terminal.text)
                shell.mouse(5, shell.terminal.y)
                offset, _, _, text = shell.snapshot()
                self.assertEqual(offset, 1)
                self.assertEqual(text.replace(r"\u200d", "\u200d"), buffer)
                shell.mouse(next_column, shell.terminal.y)
                self.assertEqual(shell.snapshot()[::3], (6, text))

    def test_click_on_an_escaped_joiner_across_a_soft_wrap(self):
        with Shell(columns=10, options="unsetopt combiningchars") as shell:
            shell.ready()
            shell.paste("abc👩\u200d💻def")
            shell.mouse(2, 2)
            self.assertEqual(shell.snapshot()[0], 4)

    def test_clicks_leave_a_literal_emoji_modifier_in_place(self):
        with Shell(options="setopt combiningchars") as shell:
            shell.ready()
            shell.paste("abc👍🏽def")
            shell.mouse(5, shell.terminal.y)
            self.assertEqual(shell.snapshot()[::3], (8, "abc👍🏽def"))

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
            shell.wait(lambda: (shell.terminal.x, shell.terminal.y) == (3, 2))
            self.assertEqual(shell.snapshot()[0], 9)
            shell.resize(12, 12)
            # A resize can redraw at a different screen row, so get the
            # displayed anchor before selecting a known second-row cell.
            shell.input("\x01")
            shell.wait(lambda: shell.terminal.x == 4)
            target = (2, shell.terminal.y + 1)
            shell.mouse(*target)
            shell.wait(lambda: (shell.terminal.x, shell.terminal.y) == target)
            self.assertEqual(shell.snapshot()[0], 10)

    def test_wrapped_ascii_click_does_not_move_caret_to_start(self):
        with Shell(columns=10) as shell:
            shell.ready()
            shell.input("abcdefghijkl")
            original_position = (shell.terminal.x, shell.terminal.y)
            shell.mouse(3, 2)
            self.assertEqual(shell.terminal.cursor_queries, [original_position] * 2)
            self.assertEqual(shell.snapshot()[0], 9)

    def test_single_line_zle_clicks_stay_in_the_visible_edit(self):
        with Shell(columns=16, rows=8, options="setopt singlelinezle") as shell:
            shell.ready()
            shell.input("echo first\r")
            shell.wait(lambda: "\r\nfirst\r\n" in shell.terminal.text)
            shell.paste("abcdefghijklmnopqrst")
            row = shell.terminal.y
            self.assertEqual(shell.terminal.x, 8)
            # Columns 1 and 16 contain a continuation marker and the margin.
            for column, click_row in ((15, row - 1), (1, row), (16, row)):
                shell.mouse(column, click_row)
                self.assertEqual(shell.terminal.x, 8)
            shell.mouse(4, row)
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (17, "abcdefghijklmnopXqrst"))

    def test_native_single_line_zle_masks_the_right_marker_and_maps_the_final_cell(self):
        options = self.alacritty + "; setopt singlelinezle; RPROMPT=right"
        with Shell(columns=16, rows=8, options=options) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.paste("abcdefghijklmnopqrst")
            shell.input(b"\x01")
            row = shell.terminal.y
            self.assertTrue(shell.native_click(15, row))
            self.assertTrue(shell.native_click(2, row))
            self.assertEqual(shell.snapshot()[::3], (0, "abcdefghijklmnopqrst"))
            shell.input(b"\x03")
            shell.wait(shell.terminal.native_clicks_active)
            shell.input(b"abcdef\x01")
            self.assertTrue(shell.native_click(10, shell.terminal.y))
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (7, "abcdefX"))

    def test_native_click_in_a_two_row_terminal(self):
        with Shell(columns=20, rows=2, options=self.alacritty) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.input("abcdef")
            self.assertTrue(shell.native_click(6, shell.terminal.y))
            shell.wait(lambda: shell.terminal.x == 6)
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (3, "abXcdef"))

    def test_native_click_when_terminfo_has_no_cursor_up(self):
        with Shell(columns=16, rows=8, options=self.alacritty, term="zsh-mouse-no-up") as shell:
            shell.wait(shell.terminal.native_clicks_active)
            shell.input("echo first\r")
            shell.wait(lambda: "\r\nfirst\r\n" in shell.terminal.text)
            shell.paste("abcdefghijklmnopqrst")
            row = shell.terminal.y
            self.assertEqual(shell.terminal.x, 8)
            self.assertTrue(shell.native_click(15, row - 1))
            self.assertEqual(shell.terminal.x, 8)
            self.assertTrue(shell.native_click(4, row))
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (17, "abcdefghijklmnopXqrst"))

    def test_single_line_zle_maps_wide_characters_and_escaped_newlines(self):
        with Shell(options="setopt singlelinezle; PROMPT='%F{red}p>%f '") as shell:
            shell.ready()
            shell.paste("a日\nb猫")
            shell.mouse(6, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 1)
            shell.mouse(8, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 2)
            shell.mouse(12, shell.terminal.y)
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (6, r"a日\nb猫X"))

    def test_single_line_zle_enabled_during_an_edit_ignores_previous_rows(self):
        widgets = r"""
single_line_view() { setopt singlelinezle; zle -I; zle .reset-prompt; }
zle -N single_line_view
bindkey '^X^G' single_line_view
"""
        with Shell(columns=16, rows=8, options=widgets) as shell:
            shell.ready()
            shell.input("echo first\r")
            shell.wait(lambda: "\r\nfirst\r\n" in shell.terminal.text)
            shell.input(b"\x18\x07")
            shell.paste("abcdefghijklmnopqrst")
            shell.mouse(15, shell.terminal.y - 1)
            self.assertEqual(shell.snapshot()[::3], (20, "abcdefghijklmnopqrst"))

    def test_long_ascii_edit_maps_directly_across_many_rows(self):
        with Shell(columns=120, rows=80, options=self.ghostty) as shell:
            shell.wait(lambda: shell.terminal.prompt_clicks and ("h", 2004) in shell.terminal.events)
            text = "a" * 4800
            shell.paste(text)
            self.assertTrue(shell.native_click(50, 36))
            shell.wait(lambda: (shell.terminal.x, shell.terminal.y) == (50, 36))
            self.assertEqual(shell.snapshot()[::3], (4246, text))

    def test_native_click_moves_within_a_scrolled_wrapped_edit(self):
        text = "".join(f"line-{n:03}-abcdefghijk" for n in range(20))
        with Shell(columns=20, rows=6, options=self.alacritty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            self.assertEqual((terminal.x, terminal.y), (4, 6))
            self.assertTrue(shell.native_click(4, 1))  # ZLE's top continuation marker.
            self.assertEqual((terminal.x, terminal.y), (4, 6))
            shell.input(b"\x02")
            self.assertTrue(shell.native_click(4, 6))  # The final caret is still visible.
            self.assertEqual((terminal.x, terminal.y), (4, 6))
            self.assertTrue(shell.native_click(7, 3))
            shell.wait(lambda: terminal.x == 7)
            shell.input("X")
            offset = text.index("line-017") + 3
            self.assertEqual(shell.snapshot()[::3], (offset + 1, text[:offset] + "X" + text[offset:]))

    def test_native_click_ignores_the_bottom_marker_of_a_clipped_edit(self):
        text = "".join(f"line-{n:03}-abcdefghijk" for n in range(20))
        with Shell(columns=20, rows=6, options=self.alacritty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            shell.input(b"\x01")
            self.assertEqual((terminal.x, terminal.y), (4, 1))
            self.assertTrue(shell.native_click(17, 6))
            self.assertEqual((terminal.x, terminal.y), (4, 1))
            self.assertTrue(shell.native_click(7, 3))
            shell.wait(lambda: terminal.x == 7)
            shell.input("X")
            offset = text.index("line-002") + 3
            self.assertEqual(shell.snapshot()[::3], (offset + 1, text[:offset] + "X" + text[offset:]))

    def test_native_click_maps_a_scrolled_multiline_edit_with_japanese_text(self):
        text = "\n".join(f"{n:02} 日本語 abcdefghijklmnopqrst" for n in range(20))
        with Shell(columns=20, rows=6, options=self.alacritty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            self.assertEqual((terminal.x, terminal.y), (11, 6))
            self.assertTrue(shell.native_click(5, 3))  # Second cell of 日 on line 18.
            shell.wait(lambda: terminal.x == 4)
            shell.input("X")
            offset = text.index("18 日本語") + 3
            expected = (text[:offset] + "X" + text[offset:]).replace("\n", r"\n")
            self.assertEqual(shell.snapshot()[::3], (offset + 1, expected))

    def test_native_click_maps_a_scrolled_line_with_japanese_soft_wraps(self):
        text = "".join(f"{n:02}日本語食b京都" for n in range(24))
        with Shell(columns=21, rows=6, options=self.alacritty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            anchor = (terminal.x, terminal.y)
            self.assertEqual(anchor, (14, 6))
            self.assertTrue(shell.native_click(21, 3))  # Padding before the next 語.
            self.assertEqual((terminal.x, terminal.y), anchor)
            self.assertTrue(shell.native_click(7, 3))  # Second cell of the preceding 語.
            shell.wait(lambda: terminal.x == 6)
            self.assertTrue(shell.native_click(3, 3))  # Second cell of 日 on the same row.
            shell.wait(lambda: terminal.x == 2)
            self.assertTrue(shell.native_click(7, 3))
            shell.wait(lambda: terminal.x == 6)
            self.assertEqual(terminal.cursor_queries, [anchor] * 4 + [(6, 3)] * 2 + [(2, 3)] * 2)
            shell.input("X")
            offset = text.index("19日本語食") + 4
            self.assertEqual(shell.snapshot()[::3], (offset + 1, text[:offset] + "X" + text[offset:]))

    def test_native_click_skips_conflicting_wrapped_wide_cell_offsets(self):
        text = (
            "a日日a日日aa日日日日a日日aaa日日a日a日日日a日日a日a日日a日"
            "a日日aaaa日aaaaa日日日a日aaaaaa日a日a日"
        )
        options = self.alacritty + "; ZSH_MOUSE_DEBUG=true"
        with Shell(columns=7, rows=6, options=options) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            anchor = (terminal.x, terminal.y)
            self.assertEqual(anchor, (3, 6))
            self.assertTrue(shell.native_click(1, 5))
            shell.wait(lambda: len(terminal.cursor_queries) == 2)
            self.assertEqual(shell.snapshot()[::3], (len(text), text))
            self.assertEqual(terminal.cursor_queries, [anchor] * 2)
            shell.input("\x15zsh-mouse status\r")
            self.assertIn("wrapped layout has conflicting offsets for this click", terminal.text)

    def test_native_click_skips_wide_wrapped_edit_with_a_clipped_tail(self):
        text = "".join(f"{n:02}日本語食b京都" for n in range(24))
        with Shell(columns=21, rows=6, options=self.alacritty) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            shell.input(b"\x01")
            shell.wait(lambda: (terminal.x, terminal.y) == (4, 1))
            # An overflowing ellipsis can appear one row above the bottom.
            self.assertTrue(shell.native_click(18, 5))
            self.assertEqual(shell.snapshot()[::3], (0, text))
            self.assertEqual(terminal.cursor_queries, [(4, 1)] * 2)

    def test_native_click_maps_the_first_wide_line_without_scrolling_for_a_probe(self):
        text = "\n".join(f"日本語 {n:02} abcdefghijklmnopqrst" for n in range(12))
        options = self.alacritty + "; bindkey '^X^A' beginning-of-buffer-or-history"
        with Shell(columns=20, rows=6, options=options) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            shell.input(b"\x18\x01")
            self.assertEqual((terminal.x, terminal.y), (4, 1))
            self.assertTrue(shell.native_click(2, 3))  # The second 日's second cell.
            shell.wait(lambda: terminal.x == 1)
            self.assertEqual(len(terminal.cursor_queries), 2)
            shell.input("X")
            offset = text.index("\n") + 1
            expected = (text[:offset] + "X" + text[offset:]).replace("\n", r"\n")
            self.assertEqual(shell.snapshot()[::3], (offset + 1, expected))

    def test_native_click_ignores_a_top_marker_even_if_predisplay_wraps_first(self):
        widgets = r"""
show_prefix() { PREDISPLAY=$'prev\nprev\nprev\nprev\nprev\nprev\npre '; }
place_cursor() { CURSOR=36; }
autoload -Uz add-zle-hook-widget
add-zle-hook-widget line-pre-redraw show_prefix
zle -N place_cursor
bindkey '^X^A' place_cursor
"""
        text = "".join(f"line-{n:03}-abcdefghijk" for n in range(10))
        with Shell(columns=20, rows=6, options=self.alacritty + widgets) as shell:
            terminal = shell.terminal
            shell.wait(terminal.native_clicks_active)
            shell.paste(text)
            shell.input(b"\x18\x01")
            self.assertEqual((terminal.x, terminal.y), (1, 3))
            self.assertTrue(shell.native_click(6, 1))
            self.assertEqual((terminal.x, terminal.y), (1, 3))
            self.assertTrue(shell.native_click(9, 4))
            shell.wait(lambda: terminal.x == 9)
            shell.input("X")
            offset = text.index("line-003") + 4
            self.assertEqual(shell.snapshot()[::3], (offset + 1, text[:offset] + "X" + text[offset:]))

    def test_caret_is_restored_while_waiting_for_the_origin_reply(self):
        with Shell() as shell:
            shell.ready()
            shell.input("a日本bc")
            original_position = (shell.terminal.x, shell.terminal.y)
            # Answer the current-position query but hold the origin reply.
            shell.terminal.cursor_report_limit = 2
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: 1006 not in shell.terminal.modes)
            self.assertEqual(len(shell.terminal.cursor_queries), 6)
            self.assertEqual(shell.terminal.position_at_mouse_reset, original_position)
            self.assertNotIn(2026, shell.terminal.modes)
            shell.input("!")
            self.assertEqual(shell.snapshot()[::3], (6, "a日本bc!"))

    def test_complex_click_does_not_display_the_probe_position(self):
        for sync_supported, expected_modes in (
            (True, [("h", 2026), ("l", 2026)]),
            (False, [("l", 25), ("h", 25)]),
        ):
            with self.subTest(sync_supported=sync_supported), Shell() as shell:
                shell.terminal.sync_supported = sync_supported
                shell.ready()
                shell.paste("a日本bc")
                original_position = (shell.terminal.x, shell.terminal.y)
                start = len(shell.terminal.events)
                shell.mouse(6, shell.terminal.y)
                self.assertEqual(shell.terminal.visible_cursor_queries, [original_position] * 2)
                self.assertEqual(shell.terminal.events[start:], expected_modes)
                self.assertEqual(shell.snapshot()[0], 1)

    def test_complex_click_preserves_existing_render_modes(self):
        for sync_active, caret_visible in ((True, True), (False, False)):
            modes = {2026} if sync_active else ()
            with self.subTest(sync_active=sync_active), Shell(modes=modes) as shell:
                shell.terminal.sync_supported = sync_active
                if not caret_visible:
                    shell.terminal.modes.discard(25)
                shell.ready()
                shell.input("a日本bc")
                start = len(shell.terminal.events)
                shell.mouse(6, 1)
                self.assertEqual(shell.terminal.events[start:], [])
                self.assertEqual(shell.snapshot()[0], 1)

    def test_optional_display_modes_can_go_unanswered(self):
        with Shell() as shell:
            shell.terminal.unreported_modes.update((25, 2026))
            shell.ready()
            shell.paste("a日本\nabc")
            original_position = (shell.terminal.x, shell.terminal.y)
            start = len(shell.terminal.events)
            shell.mouse(2, 2)
            self.assertEqual(shell.terminal.events[start:], [])
            self.assertEqual(shell.terminal.cursor_queries, [original_position] * 2)
            self.assertEqual(shell.snapshot()[0], 5)

    def test_click_past_a_known_multiline_row_does_not_probe_the_origin(self):
        with Shell(options=self.ghostty) as shell:
            terminal = shell.terminal
            terminal.unreported_modes.update((25, 2026))
            shell.wait(terminal.native_clicks_active)
            shell.paste("a日本\nabc")
            anchor = (terminal.x, terminal.y)
            self.assertTrue(shell.native_click(anchor[0] + 2, anchor[1]))
            shell.wait(lambda: len(terminal.cursor_queries) == 2)
            self.assertEqual(shell.snapshot()[::3], (7, r"a日本\nabc"))
            self.assertEqual(terminal.visible_cursor_queries, [anchor] * 2)

    def test_click_before_the_caret_on_the_first_wide_line_needs_no_origin_probe(self):
        option = r"""
place_cursor_on_first_line() { CURSOR=3; }
zle -N place_cursor_on_first_line
bindkey '^X^A' place_cursor_on_first_line
"""
        with Shell(options=self.ghostty + option) as shell:
            terminal = shell.terminal
            terminal.unreported_modes.update((25, 2026))
            shell.wait(terminal.native_clicks_active)
            shell.paste("a日本cd\nq堂z")
            shell.input(b"\x18\x01")
            shell.wait(lambda: (terminal.x, terminal.y) == (9, 1))
            self.assertTrue(shell.native_click(6, 1))  # Second cell of 日.
            shell.wait(lambda: (terminal.x, terminal.y) == (5, 1))
            self.assertEqual(terminal.visible_cursor_queries, [(9, 1)] * 2)
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (2, r"aX日本cd\nq堂z"))

    def test_exit_during_probe_restores_synchronized_output(self):
        option = r"""
exit_on_sync() {
    functions -c _zsh_mouse_write original_mouse_write
    _zsh_mouse_write() {
        original_mouse_write "$@" || return
        if [[ $1 == $'\e[?2026h' ]]; then exit 0; fi
    }
}
zle -N exit_on_sync
bindkey '^X^F' exit_on_sync
"""
        with Shell(options=option) as shell:
            shell.ready()
            shell.input("a日本bc\x18\x06")
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: shell.eof)
            self.assertIn(("h", 2026), shell.terminal.events)
            self.assertFalse(shell.terminal.modes & {1000, 1006, 2026})

    def test_cursor_reports_recover_at_the_next_prompt(self):
        with Shell() as shell:
            shell.ready()
            shell.input("abcdef")
            shell.terminal.reports = False
            shell.send(b"\x1b[<0;6;1M")
            shell.wait(lambda: 1006 not in shell.terminal.modes)
            shell.terminal.reports = True
            # Wait for the current widget to return before sending SIGINT.
            self.assertEqual(shell.snapshot()[3], "abcdef")
            shell.send(b"\x03")
            shell.ready()
            shell.input("abcdef")
            shell.mouse(6, shell.terminal.y)
            self.assertEqual(shell.snapshot()[0], 2)

    def test_modes_reset_on_accept_interrupt_and_exit(self):
        with Shell() as shell:
            shell.ready()
            shell.input("print -r -- EXECUTED\r")
            self.assertIn("\x1b[?1000l\x1b[?1006l", shell.terminal.text.split("\r\nEXECUTED")[0])
            shell.input("discard\x03")
            self.assertGreaterEqual(shell.terminal.events.count(("l", 1006)), 2)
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

    def test_sgr_mode_retry_uses_fresh_ownership_reports(self):
        with Shell(respond=False) as shell:
            shell.wait(lambda: ("h", 2004) in shell.terminal.events)
            shell.terminal.respond = True
            shell.terminal.modes.add(1003)
            old_modes = (7, 9, 1000, 1001, 1002, 1003, 1005, 1006, 1015, 1016)
            old_replies = "".join(f"\x1b[?{mode};2$y" for mode in old_modes).encode()
            shell.terminal.before_mode_reports[12] = old_replies + b"queued"
            shell.send(b"\x03")
            shell.wait(lambda: shell.terminal.events.count(("h", 2004)) == 2)
            self.assertEqual(shell.snapshot()[::3], (6, "queued"))
            self.assertNotIn(("h", 1006), shell.terminal.events)
            self.assertNotIn(("l", 1003), shell.terminal.events)
            shell.terminal.modes.discard(1003)
            shell.send(b"\x03")
            shell.ready()
            shell.input("abcdef")
            shell.mouse(6, shell.terminal.y)
            self.assertEqual(shell.snapshot()[::3], (2, "abcdef"))

    def test_sgr_mode_probe_stops_after_three_unanswered_prompts(self):
        with Shell(respond=False) as shell:
            for prompt in range(1, 5):
                shell.wait(lambda: shell.terminal.events.count(("h", 2004)) == prompt)
                if prompt < 4:
                    self.assertEqual(shell.snapshot()[::3], (0, ""))
                    shell.send(b"\x03")
            self.assertEqual(shell.terminal.text.count("\x1b[?9$p"), 3)
            self.assertNotIn(("h", 1006), shell.terminal.events)
            shell.terminal.respond = True
            shell.send(b"\x18\x05")
            shell.ready()

    def test_tab_and_wrapped_wide_character(self):
        with Shell(columns=10) as shell:
            shell.ready()
            shell.paste("a\tb")
            shell.mouse(7, 1)
            self.assertEqual(shell.snapshot()[0], 1)
        with Shell(columns=10) as shell:
            shell.ready()
            shell.input("abcdef日z")
            shell.mouse(2, 2)
            self.assertEqual(shell.snapshot()[0], 6)

    def test_tab_wrap_keeps_right_prompt_cells_outside_the_edit(self):
        with Shell(columns=16, options=self.alacritty + "; RPROMPT=RIGHT; RPROMPT_INDENT=0") as shell:
            shell.wait(shell.terminal.native_clicks_active)
            first_row = shell.terminal.y
            shell.paste("abcdef\txyz")
            self.assertTrue(shell.native_click(15, first_row))
            self.assertEqual(shell.snapshot()[::3], (10, r"abcdef\txyz"))
            first_row = shell.terminal.y - 1
            self.assertTrue(shell.native_click(10, first_row))
            self.assertEqual(shell.snapshot()[::3], (6, r"abcdef\txyz"))
            self.assertTrue(shell.native_click(1, shell.terminal.y + 1))
            self.assertEqual(shell.snapshot()[::3], (7, r"abcdef\txyz"))

    def test_wide_suggestion_wrap_does_not_shift_edit_offsets(self):
        option = '''
suggest() { POSTDISPLAY='日more'; }
autoload -Uz add-zle-hook-widget
add-zle-hook-widget line-pre-redraw suggest
'''
        with Shell(columns=10, options=self.alacritty + option) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            first_row = shell.terminal.y
            shell.paste("abcdef")
            self.assertEqual((shell.terminal.x, shell.terminal.y), (1, first_row + 1))
            self.assertTrue(shell.native_click(5, first_row))
            shell.wait(lambda: (shell.terminal.x, shell.terminal.y) == (5, first_row))
            shell.input("X")
            self.assertEqual(shell.snapshot()[::3], (2, "aXbcdef"))

    def test_wrapped_wide_suggestion_and_its_padding_are_not_editable(self):
        option = '''
suggest() { POSTDISPLAY='日more'; }
autoload -Uz add-zle-hook-widget
add-zle-hook-widget line-pre-redraw suggest
'''
        with Shell(columns=10, options=self.alacritty + option) as shell:
            shell.wait(shell.terminal.native_clicks_active)
            first_row = shell.terminal.y
            shell.input("abcdef\x02")
            self.assertTrue(shell.native_click(10, first_row))
            self.assertTrue(shell.native_click(1, first_row + 1))
            self.assertEqual(shell.snapshot()[::3], (5, "abcdef"))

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

    def test_first_suggestion_cell_does_not_move_caret_to_buffer_end(self):
        option = '''
suggest() { POSTDISPLAY='suggestion'; }
autoload -Uz add-zle-hook-widget
add-zle-hook-widget line-pre-redraw suggest
'''
        with Shell(options=option) as shell:
            shell.ready()
            shell.input("abcdef\x01")
            shell.mouse(10, 1)
            self.assertEqual(shell.snapshot()[0], 0)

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

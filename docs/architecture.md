# Architecture

`zsh-mouse.plugin.zsh` loads the runtime once in interactive Zsh.
`src/hooks.zsh` installs widgets, checks keymap conflicts, and manages the
terminal modes. `src/mouse.zsh` handles the wire protocol and gestures.
`src/cursor.zsh` maps visible cells to ZLE offsets using the width rules
in `src/unicode.zsh`. `src/config.zsh` defines the settings and commands.
`src/native.zsh` selects the backend and manages prompt metadata and edit-session signaling.

## Native prompt clicks

The default backend decorates PS1 and PS2 with OSC 133 prompt marks. It
adds `click_events=1` to existing marks while preserving their other options.
The terminal recognizes prompt clicks and delivers their cells as ordinary
SGR-shaped click frames on the PTY. The backend leaves tracking off, so
terminal selection continues to use the rendered screen and scrollback.
The ZLE widget checks the editable region and updates `CURSOR`.
It expects mode 1006 to be reset for the CPR frame marker.

The `click_events=1` report and CPR need to refer to the same screen rows.
The terminal can display scrollback rows above the active screen and shift
the visible active rows down. A viewport row alone cannot tell ZLE which
screen row was clicked. The [terminal patches](../integrations/terminal-patches/README.md)
perform this translation before reporting the click and exclude historical
rows from caret positioning. Selection still uses the viewport.
Patched Ghostty also checks for an unmodified primary press and release
before sending absolute prompt click reports. Its native selection and
application mouse handlers keep priority. A pending click waits out the
terminal's press-to-press multi-click interval using a one-shot timer in
the terminal I/O thread. On expiration, the surface checks the click ID,
current prompt, and screen revision. The I/O thread checks the revision
again before writing the click. New user input or screen changes can
cancel a pending click. Word and line selection are applied as usual
while the single-click report is pending.

Ghostty uses the OSC 133 input state to check absolute-click delivery.
`B` opens the input after `A;click_events=1`. `C` and `D` close it
immediately, including on the current prompt row. The row marker stays
available for navigation. A new prompt without a click option does not
inherit absolute click reporting from the previous prompt.

Ghostty ends semantic input when ZLE leaves. Kitty uses a command-output
mark on the row after the accepted edit. Its bundled preexec hook retains
ownership of that mark and command metadata when installed. Patched Kitty
uses an additional OSC 133 edit signal for prompts that request it.
`B;click_events=1` starts delivery and `B;click_events=0` ends it.
The end signal goes in ZLE's exit sequence and leaves the terminal's
prompt marks intact. Explicit disable removes the plugin's own prompt
decorations where they are still present. A prompt widget can invoke
precmd hooks during a live edit without triggering shell-exit cleanup.
If a later prompt hook replaces the decorated prompt before ZLE starts,
the line-init hook decorates the replacement and redraws once with the
shell's prompt expansion options.
Native backends are selected for recognized direct terminal sessions.
Other sessions stay in ordinary terminal mode unless the user enables
the legacy backend.

Patched WezTerm advertises the integration to its local shells. The shell
signals whether ZLE is editing with a pane-local OSC 1337 user variable.
The plugin leaves the prompt strings untouched and adds the inactive
marker to ZLE's existing exit sequence. WezTerm checks the pane, terminal
revision, and active cell on press and release. A matching left-click on
the default selection action reaches ZLE after WezTerm handles selection
and links. Tracking stays off, and the plugin checks which cells are
editable.

Patched iTerm2 uses the same OSC 1337 edit signal as WezTerm. It
recognizes an unmodified click on the same live-screen cell after its
selection handler runs. The terminal checks the edit generation,
geometry, focus, and application mouse mode before reporting. The report
goes only to the clicked session, including when input broadcasting is
enabled. ZLE then checks the editable cells and moves its caret.

Patched Code - OSS uses an OSC 633 edit signal with a capability value
generated when a local PTY process starts. Its click handler calls xterm's
PTY input method without triggering xterm's user-input actions such as
scrolling to the bottom. A pointer release is matched to its press using
the active-screen cell and current terminal geometry. The handler drops
pending clicks on a resize, viewport change, input, or output.

Patched Alacritty advertises its capability to newly spawned shells.
DEC private mode 16270 opens and closes the edit session without changing
the application mouse modes. The shell uses ZLE's built-in exit sequence
to reset it. Alacritty rejects stale presses when its viewport, geometry,
or PTY output changes. After native selection and link handling, a
completed single click waits out the native multi-click interval. Further
button presses cancel the pending report. If a printable key is sent to
the PTY first, the terminal includes the displayed caret position in an
extended report and sends it before the key. ZLE compares that position
with a fresh cursor report. A matching click can apply before the
printable text is replayed. Control sequences, paste, or a retried query
cancel this ordered path. The shell still checks whether the target cell
belongs to the live edit.

Widgets that start interactive programs can use `zsh-mouse-run-widget`.
It closes the edit's mouse session before running the widget. Ghostty
and standard Kitty builds use an output marker on a separate row.
Patched Kitty, WezTerm, Alacritty, iTerm2, and Code - OSS use their edit-session signals. The wrapper
resumes click handling when the program returns to ZLE.

## Legacy terminal ownership

With `ZSH_MOUSE_BACKEND=sgr`, ZLE line initialization requests the states of
tracking modes 9, 1000, 1001, 1002, and 1003 and encoding modes 1005, 1006,
1015, and 1016. A reported active mode leaves the terminal as it is.
Normal operation requires a reset (2) response for modes 1000 and 1006.
Optional modes can report unrecognized (0) or permanently reset (4).
The ownership probe requires a leading mode report and a complete set
of mouse mode replies. A missed probe is retried at the next ZLE prompt,
with up to three attempts. Each attempt uses a different leading mode
query so stale replies cannot authorize taking over an active mode.
The plugin requests these mode states without changing them.

The plugin enables SGR cell coordinates (DECSET 1006) and normal
button tracking (DECSET 1000). Drag selection uses button-event tracking
(1002) when available. All-motion tracking (1003) is checked for ownership.
X10, UTF-8, urxvt, and pixel-coordinate mouse reports are outside the
implemented input formats.

The plugin adds its two reset sequences to the second ZLE bracketed-paste
string for the duration of the edit. ZLE emits that string on exit,
including Zsh 5.9 paths that skip the line-finish hook on interruption
or direct exit from a widget. The finish, precmd, preexec, and exit
hooks restore the paste parameter. Dynamic disable writes the reset
immediately. Existing hook implementations are composed through
`add-zle-hook-widget` and `add-zsh-hook`.

## Input and cursor queries

ZLE dispatches the SGR prefix to the mouse widget. The parser reads a
bounded `ESC [ < flags ; column ; row M/m` frame from the ZLE key queue.
It validates each decimal field before arithmetic. The flag byte encodes
the button, motion, and Shift/Alt/Control bits. `M` represents a press
or motion, while `m` represents a release. Only left-button events
act on the buffer.

ZLE exposes a character offset through `CURSOR` but has no parameter for
the absolute screen origin of `BUFFER`. The widget samples the current
position with `zle -R` and a cursor position report (CPR). For printable
ASCII without explicit line breaks, it subtracts `CURSOR` from the sampled
position across any soft wraps. Explicit newlines can anchor the layout
from the current caret and remove the need to sample the start of the
buffer. Other input can require a second sample to
locate the start of the buffer and check the layout against viewport
movement. When a sample needs a temporary caret position, the widget sends
the request and redraws at the original caret before waiting for the reply.
The first query also asks about synchronized output (2026) and cursor
visibility (25). When available, synchronization batches the two redraws
so the terminal presents them together. Otherwise the widget can hide a
confirmed visible cursor for the probe. Each mode is restored before the
reply is read, with a second cleanup path on ZLE exit.
These samples account for the displayed prompt, including ANSI styles and
preceding prompt lines, without re-expanding it.
On a printable first line with wide glyphs, the widget can also use one
sample if the caret column exceeds the width of the preceding glyphs
and the layout fits below the caret. In that case the prefix has not
wrapped and the report identifies its starting column.

Each query reads at most 512 input bytes and normally waits up to 120 ms.
A native click can wait 120 ms more for the same reply when there is no
queued input. If the editor and prompt layout are still current,
either backend can make one fresh probe with a different mode query as
its marker (1000 instead of 1006). Terminal replies arrive in request
order, so a complete response from the first probe before that marker
is consumed without using its position. The mode queries leave tracking
unchanged.

A reply to a mode query followed by two matching CPRs indicates a
cursor response, which reduces ambiguity with modified function keys.
The same frame queries DEC origin mode (6) and left-right margin mode
(69) before the CPRs. Origin mode can make a CPR relative to the scroll
region. Horizontal margins can change wrapping within a screen row.
The widget skips the click when either mode reports active or the query
lacks either mode reply. An explicit unrecognized-mode reply means the
mode is unavailable. The checks run again for the next click and leave
the terminal's modes and margins as they were.

Other input read during the probe is returned to ZLE in order with
`zle -U`. Queued input cancels a native click or a retried click.
The mouse event parser can finish reading a bounded click frame from
bytes already queued when its deadline expires. It still stops waiting
for bytes that have yet to arrive.
If a bracketed paste is already queued immediately after a click, the
widget returns the opening marker to ZLE without sending a terminal
query. ZLE's paste widget then reads the clipboard text directly.
The matcher skips bracketed paste contents and recognizes late complete
frames while ZLE is active. A late CPR without its frame can share the
bytes of a key.

If both position probes fail, the native backend leaves click delivery
open for the next click in the same edit. The new click first queries
DEC mode 7 and waits up to 120 ms for its reply. Complete stale frames
before that reply are discarded. A fresh position probe starts only
after the mode reply and only if no newer input or layout superseded the
click. If the barrier or fresh position probe fails, the plugin ends
click handling until the next edit. The legacy backend releases the
mouse modes after a failed position probe and tries again at the next
prompt. `zsh-mouse enable` restarts legacy ownership probing after
three unanswered prompts. No timer or background reader is installed.

## Cell layout

The layout uses 1-based terminal columns and 0-based ZLE character offsets.
It follows ZLE's eight-column tab stops, explicit newlines, soft wrap, and
wide-character wrap padding. Zsh's multibyte display-width expansion
provides locale-aware cell widths. With `combiningchars` set, combining
marks following a printable base occupy the same cells.

Editable cells map to the offset before the character. The final caret
is clickable when its cell is free. Prompt cells, gaps, and the right
prompt fall outside the editable map. A tab that wraps contributes its
caret at the start of the break. ZLE can put a right prompt in the
remaining cells of that row.

The multiline layout includes `POSTDISPLAY` when validating the extent
of the rendered edit and the location of the current caret. A wide
suggestion glyph can move the buffer's end caret onto the next row.
Suggestion cells stay outside hit testing. On a secondary prompt, the
mapping covers `BUFFER`. Previously accepted lines in `PREBUFFER` are
outside that prompt's editable region.

Each event uses the current terminal dimensions and skips results if the
buffer or dimensions change during the probes. Printable ASCII across
soft wraps uses direct cell arithmetic. The complex layout model caps
the buffer and its suggestion at 4096 characters in total. It rejects
emoji sequences whose literal terminal rendering can differ from ZLE's
layout. An unattached zero-width component displayed as an ASCII escape
uses the width of that escape.

When the edit scrolls vertically inside ZLE, the current caret report anchors
printable ASCII across soft wraps. A sufficiently tall layout with explicit
newlines can also anchor Unicode, tabs, and soft wraps after the first logical
line. When the caret is at the start of the buffer or on a printable ASCII
first line, its report can supply the first line's starting column. The
widget skips rows that may contain continuation markers. The first screen row
can be ambiguous when `PREDISPLAY` spans multiple rows. These paths avoid
moving the caret to sample a position that would scroll the edit before the
original click is mapped.

For a long printable line, ZLE's glyph widths provide a map of the line
before wrapping. The widget works out the rows for each possible start
column and keeps the layouts whose caret column matches the terminal
report. It moves only when each matching layout gives the same editable
offset. This also excludes empty padding before a wide glyph wraps.
The work is bounded by the complex layout length limit. When ZLE would
clip the end of a wide-character line, rendering the continuation marker
can scroll the terminal and disconnect the caret report from the displayed
cells. The widget skips those layouts. A line that requires terminal-specific
grapheme widths or contains tabs without a reliable anchor can still
require keyboard movement.

Single-line ZLE uses a horizontal viewport. The widget keeps the current
`singlelinezle` setting through redisplay and uses Zsh's termcap module to
recognize terminals without cursor-up support and reserve the auto-margin
cell. Windows shorter than three rows also use this layout. The cursor
report determines the visible row and the printable ASCII offset; the
terminal's other rows and ZLE's continuation markers are outside the
editable region. A fully visible complex edit uses an unwrapped cell map.
The second cell of an escaped newline and the last cell of a wide glyph
can be the displayed caret position for the corresponding ZLE offset.
Tabs depend on the full prompt width, and continuation markers can split
wide glyphs. These layouts, complex display text, and attached combining
sequences are skipped in single-line mode.
Width policies for ambiguous characters, font shaping, and custom prompt
cursor movement can differ between ZLE and a terminal. Use keyboard
movement when a layout cannot be mapped.

- [Zsh Line Editor reference](https://zsh.sourceforge.io/Doc/Release/Zsh-Line-Editor.html)
- [Zsh parameter expansion and display widths](https://zsh.sourceforge.io/Doc/Release/Expansion.html)
- [Zsh 5.9 redisplay implementation](https://github.com/zsh-users/zsh/blob/zsh-5.9/Src/Zle/zle_refresh.c)
- [Zsh 5.9 editor lifecycle](https://github.com/zsh-users/zsh/blob/zsh-5.9/Src/Zle/zle_main.c)
- [XTerm mouse tracking, mode queries, and cursor reports](https://invisible-island.net/xterm/ctlseqs/ctlseqs.html)
- [Synchronized output semantics](https://contour-terminal.org/vt-extensions/synchronized-output/)

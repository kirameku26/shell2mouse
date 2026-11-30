# Architecture

`zsh-mouse.plugin.zsh` loads the runtime once in interactive Zsh.
`src/hooks.zsh` installs widgets, checks keymap conflicts, and manages the
terminal modes. `src/mouse.zsh` handles the wire protocol and gestures.
`src/cursor.zsh` maps visible cells to ZLE offsets using the width rules
in `src/unicode.zsh`. `src/config.zsh` defines the settings and commands.

## Terminal ownership

In native mode, the terminal owns click-to-move, pointer shape, and
selection. Auto mode chooses this in a direct local Ghostty session
with version 1.3 or newer. Native mode installs no mouse-report bindings
and sends no mouse-mode queries. Other sessions can opt in to native
mode to keep their terminal's own selection and pointer behavior.

At ZLE line initialization, the plugin requests the current states of
tracking modes 9, 1000, 1001, 1002, and 1003 and encoding modes 1005, 1006,
1015, and 1016. A reported active mode leaves the terminal as it is.
Normal operation requires a reset (2) response for modes 1000 and 1006.
Optional modes can report unrecognized (0) or permanently reset (4).
The entire set must answer within the deadline so the plugin can
distinguish an idle terminal from an unanswered query.

In report mode, the plugin enables SGR pixel coordinates (DECSET 1016)
when the terminal reports the mode and usable cell dimensions. Otherwise
it uses SGR cell coordinates (1006). The geometry request is `CSI 16 t`,
and geometry is refreshed with the first cursor query of a pixel click.
Multiplexed sessions use cell coordinates. Tracking uses normal button
tracking (1000) or button-event tracking (1002) when drag selection is
enabled and available. All-motion tracking (1003) is checked for
ownership. X10, UTF-8, and urxvt mouse formats are outside the model.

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
the absolute screen origin of `BUFFER`. On an actionable event, the widget
moves ZLE's cursor temporarily to offset zero and uses `zle -R` and a
cursor position report (CPR) to locate the displayed buffer. This
accounts for the displayed prompt, including ANSI styles, shell
integration escapes, and preceding prompt lines, without re-expanding
the user's prompt. A CPR at the original cursor or at the end of the
buffer checks the modeled layout and provides a guard against viewport
movement. The widget restores its temporary cursor before applying
the click.

Each query is bounded to 120 ms and 512 input bytes. A reply to a mode
query followed by two matching CPRs indicates a cursor response. This
reduces ambiguity with modified function keys that share the CPR format.
Other input read during the query is returned to ZLE in order with
`zle -U`. The matcher skips bracketed paste contents and recognizes
late complete frames while ZLE is active. Isolated late CPR bytes are
indistinguishable from keys. A failed mode or cursor probe suspends
reporting until `zsh-mouse enable` is run again. No timer or background
reader is installed.

## Cell layout

The layout uses 1-based terminal columns and 0-based ZLE character offsets.
It follows ZLE's eight-column tab stops, explicit newlines, soft wrap, and
wide-character wrap padding. Zsh's multibyte display-width expansion
provides locale-aware cell widths. With `combiningchars` set, combining
marks following a printable base occupy the same cells.

Editable cells map to the character and its nearest insertion boundary.
Pixel reports resolve the midpoint of each rendered character or tab.
With cell coordinates, a one-cell character uses its leading edge, and
the trailing cell of a double-width character maps after it. ZLE word
and line gestures use the clicked character rather than the boundary.
The final caret is clickable. Prompt cells, gaps, and the right prompt fall outside
that mapping. A visible `POSTDISPLAY` is checked for viewport fit and
excluded from the editable map. On a secondary prompt, the mapping
covers `BUFFER`; previously accepted lines in `PREBUFFER` cannot be
edited from that prompt.

Each event uses the current terminal dimensions and skips results if the
buffer or dimensions change during the probes. Single-line ZLE mode,
layouts approaching the viewport height, buffers over 4096 characters,
and recognized ambiguous emoji sequences are outside the layout model.
Width policies for ambiguous characters, font shaping, and custom prompt
cursor movement can differ between ZLE and a terminal. Use keyboard
movement when a layout cannot be mapped.

- [Zsh Line Editor reference](https://zsh.sourceforge.io/Doc/Release/Zsh-Line-Editor.html)
- [Zsh parameter expansion and display widths](https://zsh.sourceforge.io/Doc/Release/Expansion.html)
- [Zsh 5.9 redisplay implementation](https://github.com/zsh-users/zsh/blob/zsh-5.9/Src/Zle/zle_refresh.c)
- [Zsh 5.9 editor lifecycle](https://github.com/zsh-users/zsh/blob/zsh-5.9/Src/Zle/zle_main.c)
- [XTerm mouse tracking, mode queries, and cursor reports](https://invisible-island.net/xterm/ctlseqs/ctlseqs.html)
- [Ghostty prompt clicks and shell integration](https://ghostty.org/docs/install/release-notes/1-3-0#click-to-move-cursor-in-shell-prompts)

# zsh-mouse

[日本語](README.ja.md)

Click an editable character in your terminal to place the Zsh Line Editor
(ZLE) cursor before it. zsh-mouse requires Zsh 5.9 or later on macOS or
Linux. Its native backend uses Ghostty 1.3 or later and Kitty with
OSC 133 prompt clicks outside a multiplexer. Terminal source patches also
provide native click paths for WezTerm, Alacritty, iTerm2, and Code - OSS.
The terminal handles text selection and forwards prompt clicks to Zsh.
See the [compatibility notes](docs/compatibility.md) for verification status.

## Install

Keep `zsh-mouse.plugin.zsh` and its `src/` directory together. Add the
following to your `.zshrc` after your prompt, terminal shell integration,
and keymap configuration. Leave Ghostty's `cursor-click-to-move` or
Kitty's default ungrabbed left-click prompt action enabled.

```zsh
source /path/to/zsh-mouse/zsh-mouse.plugin.zsh
```

With Oh My Zsh, put the checkout in
`${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/zsh-mouse` and add
`zsh-mouse` to your existing `plugins` array. With other plugin managers,
select `zsh-mouse.plugin.zsh` as the entry point.

## Use

- Left-click a character to put the cursor before it. Both cells of a
  double-width character go to the same offset.
- Click the caret cell immediately after the buffer to move to the end.
  The editable buffer excludes the prompt, right prompt, and suggestion text.
- In Vi command mode, clicks move the cursor within the rules of that
  keymap.
- With the native backend, use the terminal's usual drag, double-click,
  triple-click, and copy gestures throughout the terminal.

Set any overrides before sourcing the plugin.

| Setting | Default | Effect |
| --- | --- | --- |
| `ZSH_MOUSE_ENABLED` | `true` | Enables the selected backend while ZLE reads a command. |
| `ZSH_MOUSE_BACKEND` | `auto` | Uses the native backend when available. `native` explicitly requests it. `sgr` opts into the previous mouse-reporting behavior. |
| `ZSH_MOUSE_DRAG_SELECT` | `false` | In `sgr` mode, extends the ZLE region while the left button is held when mode 1002 is available. |
| `ZSH_MOUSE_DOUBLE_CLICK` | `false` | In `sgr` mode, selects a ZLE word on a double-click or the logical input line on a triple-click. |
| `ZSH_MOUSE_DEBUG` | `false` | Includes the latest diagnostic in `zsh-mouse status`. |

```zsh
zsh-mouse enable
zsh-mouse disable
zsh-mouse toggle
zsh-mouse status
zsh-mouse help
```

`enable` retries terminal detection after a failed probe. The legacy SGR
backend also retries an unanswered probe on the next two prompts.
After a missing position reply, the native backend can recover on a
new click in the same edit. A failed recovery suspends clicks until the
next prompt.
`disable` also
works from a ZLE widget and relinquishes the terminal modes immediately.
At a shell prompt, `status` reports the most recent terminal state since
the line editor has already stopped by the time the command runs.
Use `zsh-mouse-run-widget` inside a wrapper for a widget that opens its own
terminal interface. See the [fzf example](docs/compatibility.md#zsh-integrations).

## Legacy mouse reporting

Existing installations that use application mouse reporting can set
`ZSH_MOUSE_BACKEND=sgr` above the source line. This backend captures
ordinary mouse gestures during editing. Its terminal selection bypass
commonly uses Shift, or Alt/Option in VS Code. An unsupported terminal
under `auto` retains its ordinary mouse behavior.

For normal terminal selection and clipboard shortcuts, keep
`ZSH_MOUSE_BACKEND=auto` on a terminal with native click support.
`zsh-mouse status` reports the last active backend as
`native (terminal)` or `SGR mouse reporting`. The same setting applies
with the default Zsh prompt and with Starship.

## Display limits

ASCII, Japanese and other wide characters, tabs, explicit newlines, soft
wraps, and common standalone emoji are supported when Zsh and the terminal
agree on cell widths. Use a UTF-8 locale. With Zsh's `combiningchars` option
enabled, attached combining marks share the base character's cell. For
emoji components that ZLE displays as escapes (for example, `<200d>`),
their visible cells map back to the original character. When ZLE emits
literal emoji sequences that can change width in the terminal, clicks
are skipped in that buffer.
When ZLE scrolls a long edit vertically, clicks can reach visible printable
ASCII across soft wraps and multiline Unicode when the caret provides a
known layout anchor. Long printable Unicode lines can also be clicked
across soft wraps when the matching layouts identify the same character.
Continuation markers are excluded. If a long wide-character line is
clipped at the bottom, or several layouts yield different offsets, use
keyboard movement. Terminal width-policy differences and custom prompts
that move the cursor independently of ZLE can also prevent mapping.

In ZLE's `singlelinezle` mode, clicks can move within the visible part
of a printable ASCII edit. Fully visible wide characters and escaped
newlines also work. Continuation markers are excluded. Tabs, complex
display text, and horizontally clipped wide-character layouts can
require keyboard movement in this mode.

In unpatched Ghostty 1.4.0 and Kitty 0.51.1, clicks can be misrouted when
scrollback and the active prompt are both visible. The optional
[terminal source patches](integrations/terminal-patches/README.md) fix
the row reported by those releases and add native click paths to WezTerm,
Alacritty, iTerm2, and Code - OSS. The compatibility notes list verification
for each build.

See the [compatibility matrix and manual checks](docs/compatibility.md) for
terminal-specific details and [architecture](docs/architecture.md) for
the protocol and layout rules.

## Tests

Run these from the checkout. The PTY suite uses Python 3.9 or later,
the standard library, and `tic` to compile a test terminfo entry.

```sh
LC_ALL=en_US.UTF-8 zsh -f tests/unit.zsh
python3 -m unittest discover -s tests -v
```

[MIT License](LICENSE) (c) 2026 kirameku.

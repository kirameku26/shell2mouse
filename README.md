# zsh-mouse

Click within an editable command line to move its cursor. zsh-mouse runs
in interactive Zsh 5.9 or later on macOS and Linux using standard modules.
It can leave mouse input to your terminal or use SGR mouse reports to act
directly on the Zsh Line Editor (ZLE).

## Install

Keep `zsh-mouse.plugin.zsh` and its `src/` directory together. Add the
following to your `.zshrc` after your prompt and keymap configuration.

```zsh
source /path/to/zsh-mouse/zsh-mouse.plugin.zsh
```

With Oh My Zsh, put the checkout in
`${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/zsh-mouse` and add
`zsh-mouse` to your existing `plugins` array. With other plugin managers,
select `zsh-mouse.plugin.zsh` as the entry point.

## Use

### Native terminal selection

The default `auto` mode leaves mouse input to Ghostty 1.3 and later in a
direct local session. With Ghostty's Zsh shell integration and
`cursor-click-to-move = true`, left-click moves the cursor and ordinary
left-drag selects terminal text for copying, including scrollback. The
terminal keeps its usual I-beam pointer and its own click precision.

Use `ZSH_MOUSE_MODE=native` to keep ordinary terminal selection and the
terminal's pointer in any emulator. Cursor movement then uses the
emulator's own feature where available, such as Option-click in iTerm2.

### ZLE editing

Set `ZSH_MOUSE_MODE=report` before sourcing to use the plugin's cursor
movement and editable selection, including in Ghostty.

- Click the left half of a character to move before it and the right half
  to move after it when pixel reports and cell dimensions are available.
  With cell coordinates, the first and second cells of a double-width
  character give the same two choices. Single-cell characters use their
  leading edge in this fallback.
- Click the caret cell immediately after the buffer to move to the end.
  Clicks in the prompt, right prompt, suggestion text, or scrollback are
  outside the editable buffer.
- Left-drag selects an editable ZLE region by default when mode 1002 is
  available. Shift-click extends the region if the terminal forwards the
  modifier. Double- and triple-click selection can be enabled separately.
- In Vi command mode, clicks move the cursor within the rules of that
  keymap. Selection gestures are available in Emacs and Vi insert mode.

Set overrides before sourcing the plugin. This example enables the
plugin's editable selection gestures.

```zsh
ZSH_MOUSE_ENABLED=true
ZSH_MOUSE_MODE=report
ZSH_MOUSE_DRAG_SELECT=true
ZSH_MOUSE_DOUBLE_CLICK=true
ZSH_MOUSE_DEBUG=false
```

| Setting | Default | Effect |
| --- | --- | --- |
| `ZSH_MOUSE_ENABLED` | `true` | Requests mouse reporting while ZLE reads a command. |
| `ZSH_MOUSE_MODE` | `auto` | Uses native terminal behavior in direct Ghostty 1.3+ sessions and reporting elsewhere. `native` and `report` explicitly choose the behavior. |
| `ZSH_MOUSE_DRAG_SELECT` | `true` | Extends the editable region while dragging in report mode when mode 1002 is available. |
| `ZSH_MOUSE_DOUBLE_CLICK` | `false` | Selects a word on a double-click or the logical input line on a triple-click. |
| `ZSH_MOUSE_DEBUG` | `false` | Includes the latest diagnostic in `zsh-mouse status`. |

```zsh
zsh-mouse enable
zsh-mouse disable
zsh-mouse toggle
zsh-mouse status
zsh-mouse help
```

`enable` retries terminal detection after a failed probe. `disable` also
works from a ZLE widget and relinquishes the terminal modes immediately.
These commands control the plugin's reporting. Native click-to-move follows
the terminal's settings.
At a shell prompt, `status` reports the most recent terminal state since
the line editor has already stopped by the time the command runs.

## Terminal selection and display limits

In report mode, use your terminal's mouse-reporting bypass modifier to
select terminal text or scroll through history. This is commonly Shift,
while VS Code commonly uses Alt or Option. If Shift bypasses reporting,
Shift-click cannot extend the ZLE region. The reporting protocol routes
plain drags to ZLE, so modifier-free terminal selection and normal
pointer behavior are available through native mode.

ASCII, Japanese and other wide characters, tabs, explicit newlines, soft
wraps, and common standalone emoji are supported when Zsh and the terminal
agree on cell widths. Use a UTF-8 locale. With Zsh's `combiningchars` option
enabled, attached combining marks share the base character's cell. For
multi-code-point emoji that can be shaped differently by Zsh and the
terminal (such as ZWJ emoji and flags), clicks are skipped in that buffer.
Other cases that can make the layout unavailable include buffers that
scroll inside ZLE, terminal width-policy differences, and custom prompts
that move the cursor independently of ZLE.

See the [compatibility matrix and manual checks](docs/compatibility.md) for
terminal-specific details and [architecture](docs/architecture.md) for
the protocol and layout rules.

## Tests

Run these from the checkout. The PTY suite uses Python 3.9 or later and
the standard library. Python is a test dependency.

```sh
LC_ALL=en_US.UTF-8 zsh -f tests/unit.zsh
python3 -m unittest discover -s tests -v
```

[MIT License](LICENSE) (c) 2026 kirameku.

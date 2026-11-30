# Compatibility

The PTY suite has been run with Zsh 5.9 on macOS arm64, macOS x86_64
under Rosetta, and Alpine Linux aarch64 in QEMU. A separate smoke test
using xterm.js headless 6.0.0 exercised mouse mode negotiation,
Unicode and multiline cursor mapping, resize, and teardown. It injected
mouse reports at the PTY boundary. GUI click delivery and terminal
settings still need verification for the applications below.

## Terminal emulators

A terminal needs SGR mouse tracking (1000 and 1006), DEC private mode
replies (DECRPM), and standard cursor position reports (CPR) to use
report mode. Pixel precision additionally requires 1016 and a cell-size
reply to `CSI 16 t`. Native mode leaves click precision, pointer shape,
and modifier-free terminal selection to the emulator.
Source evidence below describes protocol availability. Installed
versions, settings, and multiplexers can affect what reaches ZLE.

| Terminal | Protocol evidence and configuration | GUI verification |
| --- | --- | --- |
| Ghostty | Auto uses native behavior in a direct local 1.3+ session. Keep shell integration and `cursor-click-to-move` on for native click-to-move and ordinary selection. With `ZSH_MOUSE_MODE=report`, check `mouse-reporting` and `mouse-shift-capture`. [Shell integration](https://ghostty.org/docs/features/shell-integration) · [Configuration](https://ghostty.org/docs/config/reference#cursor-click-to-move) | Pending |
| iTerm2 | The emulator documents SGR tracking and its source includes mouse mode queries. Enable mouse reporting in the profile. Option can bypass reporting for text selection. [Protocol](https://iterm2.com/feature-reporting/) · [Mode replies](https://gitlab.com/gnachman/iterm2/-/blob/82e4781d462d0d2cc50fced133f31d60dc5076ef/sources/VT100Terminal.m#L5002) · [Selection](https://iterm2.com/documentation-one-page.html) | Pending |
| WezTerm | The source implements SGR tracking and mouse mode queries. Shift bypasses reporting by default. [Mode handling](https://github.com/wezterm/wezterm/blob/main/term/src/terminalstate/mod.rs) · [Mouse configuration](https://wezterm.org/config/mouse.html) | Pending |
| Kitty | The implementation reports normal, button-event, and SGR modes. The default Shift-left binding selects terminal text while reporting is active. [Mode handling](https://github.com/kovidgoyal/kitty/blob/master/kitty/screen.c) · [Mouse mappings](https://sw.kovidgoyal.net/kitty/conf/#opt-kitty.mouse_map) | Pending |
| Alacritty | The emulator implements reports for the required mouse modes. Shift suppresses mouse reporting. [Mode handling](https://github.com/alacritty/alacritty/blob/master/alacritty_terminal/src/term/mod.rs) · [Mouse configuration](https://alacritty.org/config-alacritty.html) | Pending |
| macOS Terminal | Apple documents application mouse reporting. The required SGR encoding and mode replies are unconfirmed. The plugin stays inactive if its probe fails. [Apple Terminal guide](https://support.apple.com/guide/terminal/turn-on-mouse-reporting-trmlc69728a5/mac) | Pending |
| VS Code Integrated Terminal | The underlying xterm.js implementation handles the required queries and modes. Alt forces terminal selection on Windows/Linux. On macOS, Option can force selection with `terminal.integrated.macOptionClickForcesSelection`. [xterm.js control sequences](https://xtermjs.org/docs/api/vtfeatures/) · [VS Code selection](https://code.visualstudio.com/docs/terminal/basics#_mouse-events) | Pending |
| Windows Terminal via WSL | Windows Terminal documents WSL mouse reporting, and its VT adapter implements replies for 1000 and 1006. The complete WSL/ConPTY route still needs a test. Shift selects terminal text. [Mode handling](https://github.com/microsoft/terminal/blob/main/src/terminal/adapter/adaptDispatch.cpp) · [Microsoft selection guide](https://learn.microsoft.com/en-us/windows/terminal/selection) | Pending |

## Zsh integrations

| Integration | Behavior or setup |
| --- | --- |
| Starship and Powerlevel10k | ZLE samples the displayed prompt, so prompt substitution and ANSI styling can be handled without evaluating the prompt again. Run the async redraw and resize checks with the theme enabled. |
| Oh My Zsh | The repository uses the standard `zsh-mouse.plugin.zsh` layout. Existing hooks and reserved key sequences can be checked using the PTY tests and a real profile. |
| zsh-autosuggestions | Suggestion text in `POSTDISPLAY` stays outside the editable region. The PTY suite exercises this with a simulated suggestion. |
| zsh-syntax-highlighting | The widget leaves highlighting to the existing ZLE redraw lifecycle. Load the highlighter according to its own installation instructions. |
| Vim, Neovim, and fzf from a command line | ZLE releases the modes before command execution, so the program can choose its own mouse settings. |
| fzf or another fullscreen program from a ZLE widget | A widget can launch a program while the outer ZLE session remains open. Suspend zsh-mouse around that widget if it needs control of the terminal. An example is below. |
| tmux | tmux needs to answer the private mode queries and pass SGR cell coordinates to the pane. Current source implements reporting 1000/1002/1006. Older versions can leave zsh-mouse inactive. tmux's own mouse bindings can intercept pane events. [Mode handling](https://github.com/tmux/tmux/blob/master/input.c) · [Mouse forwarding](https://github.com/tmux/tmux/blob/master/input-keys.c) |
| Emacs and Vi | PTY tests cover Emacs, Vi insert, and Vi command mode. Use the keyboard in transient menus and operator-pending states. |

The following optional wrapper assumes fzf installed `fzf-history-widget`.
Bind the wrapper in the keymap where you use that widget.

```zsh
mouse-safe-fzf-history() {
    local mouse_was_enabled=$ZSH_MOUSE_ENABLED
    if [[ $mouse_was_enabled == true ]]; then
        zsh-mouse disable || return
    fi
    {
        zle fzf-history-widget
    } always {
        if [[ $mouse_was_enabled == true ]]; then
            zsh-mouse enable
        fi
    }
}
zle -N mouse-safe-fzf-history
bindkey '^R' mouse-safe-fzf-history
```

## Manual verification

1. Open the terminal in a fresh session and run `zsh -df`. Record the OS,
   terminal version, `zsh --version`, and whether tmux is involved.
2. Set `ZSH_MOUSE_MODE=report` and enable `ZSH_MOUSE_DRAG_SELECT=true` and
   `ZSH_MOUSE_DOUBLE_CLICK=true`, set a UTF-8 locale, then source
   `zsh-mouse.plugin.zsh`. Run `zsh-mouse status`. If it reports a
   missing query response, record the failure and use keyboard editing.
3. Type `print -r -- abcdef`, click before `c`, then type `X`.
   The edit should read `abXcdef` after the command prefix. Repeat
   with arrow keys and with Emacs or Vi mode. Use Ctrl+C to clear the
   test buffer.
4. Set `PROMPT=$'header\n%F{cyan}mouse>%f '` and `RPROMPT='right'`.
   Enable `setopt combiningchars` and paste multiple editable lines
   containing Japanese, `e` followed by U+0301, a standalone emoji,
   and a literal tab. Click each line, both cells of a Japanese
   character, and a tab cell. Verify clicks on the prompt, suggestion
   text, and off-buffer cells leave the cursor in place. Narrow the
   window to force wraps and repeat after resizing.
5. Try drag selection, a double-click on a word, and a triple-click
   on a wrapped line. Where pixel reports are available, click each half
   of one ASCII character and confirm that the caret uses the nearest
   edge. Verify Shift-click when the terminal forwards it,
   then use its bypass modifier to select terminal text. Test the same
   click with any built-in click-to-move feature disabled.
6. Run `zsh-mouse disable`, select terminal text normally, and run
   `zsh-mouse enable` to resume. Check Ctrl+C and plain shell exit.
   Run Vim, Neovim, or fzf as a command with its own mouse mode, then
   confirm click-to-move resumes at the next ZLE prompt.
7. Repeat with the theme, ZLE plugins, or tmux enabled individually.
   Test a theme's prompt update while the edit buffer is displayed.
   Record unsupported gestures or intercepted events with the
   terminal version and modifier settings.
8. In a new Ghostty session with shell integration enabled, use the
   default `auto` mode. Check ordinary left-drag in the command line
   and scrollback, the I-beam pointer over text, and left-click
   repositioning after releasing without dragging. Verify that the
   selection and copy shortcuts remain available.

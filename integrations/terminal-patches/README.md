# Terminal source patches

| Terminal | Patch | Upstream instructions |
| --- | --- | --- |
| Ghostty `v1.4.0` | [Patch](ghostty-1.4.0-active-prompt-clicks.patch) | [Build from source](https://ghostty.org/docs/install/build) |
| Kitty `v0.51.1` | [Patch](kitty-0.51.1-active-prompt-clicks.patch) | [Build from source](https://sw.kovidgoyal.net/kitty/build/) |
| WezTerm `20240203-110809-5046fc22` | [Patch](wezterm-20240203-110809-5046fc22-active-prompt-clicks.patch) | [Build from source](https://wezterm.org/install/source.html) |
| Alacritty `v0.17.0` | [Patch](alacritty-0.17.0-active-prompt-clicks.patch) | [Build from source](https://github.com/alacritty/alacritty/blob/v0.17.0/INSTALL.md) |
| iTerm2 `v3.7.9` | [Patch](iterm2-3.7.9-active-prompt-clicks.patch) | [Build from source](https://github.com/gnachman/iTerm2/tree/v3.7.9#build-from-source) |
| Code - OSS `1.149.0` | [Patch](vscode-1.149.0-active-prompt-clicks.patch) | [Build from source](https://github.com/microsoft/vscode/wiki/How-to-Contribute#build-and-run) |

Apply each patch to a separate checkout at the listed tag and build it
using the terminal's instructions. The zsh-mouse shell installation and
terminal builds are separate steps.

```sh
git -C /path/to/terminal-checkout apply --check /path/to/terminal.patch
git -C /path/to/terminal-checkout apply /path/to/terminal.patch
```

## Ghostty and Kitty

Ghostty 1.4.0 and Kitty 0.51.1 send native prompt-click coordinates relative
to the viewport, while cursor position reports refer to the active screen.
If the viewport includes scrollback, the same row number can refer to a
different line. Zsh cannot distinguish those lines from the click and
cursor reports alone.

The patches convert displayed rows to active-screen rows and skip
prompt-click handling for history rows. Selection remains in the terminal.

The Ghostty patch also limits absolute prompt clicks to an unmodified
primary press and release with a single-click count. A drag, active
selection, or application mouse reporting takes precedence. Native word
and line selection still run through the terminal's existing handlers.
The terminal waits until its configured multi-click interval ends before
delivering an absolute prompt click. The next button press cancels it,
so the first click in a double- or triple-click can leave the caret in
place while the terminal selects text. Keyboard input, scrolling, focus
loss, resizing, and new output can also cancel a pending click. A key
typed before delivery goes to the existing caret.
The patch checks whether OSC 133 input is still open before scheduling
or writing an absolute click. Closing input on the same row preserves
the row marker for prompt navigation. Each new prompt must opt in again
with `click_events=1` to receive absolute reports.
The patch includes regression tests for the gesture filter, timer state,
input-session markers, native word and line selection, and page-list
conversion. Run them with
`zig build test-lib-vt -Dtest-filter='prompt click'`.
The Kitty patch adds `test_prompt_click_coordinates_during_scrollback` to its
mouse tests. It exercises both native report formats against Kitty's
screen model and checks that historical rows produce no click reports.
It also adds `test_prompt_click_session_preserves_the_prompt_mark`.
The patched terminal sets `KITTY_ZSH_MOUSE=1` in new local windows.
When a ZLE prompt requests edit-session signaling, terminal click
delivery follows the shell's open and close markers. The terminal
keeps the normal OSC 133 markers used for prompt navigation, output
selection, and command metadata.

In standard Kitty builds, the shell widget can ignore clicks after
dynamic disable. The terminal can still send events for its most recent
prompt until a new semantic marker takes effect.

The terminal regressions passed on macOS arm64. A separate PTY smoke test
connected live ZLE to Kitty's screen model and verified click delivery
after enable, suppression after disable, and cleanup after a widget exits
the shell. Ghostty's native core was compiled in an isolated checkout
using the unchanged shader library from the installed 1.4.0 release.
Creating the macOS app bundle requires Xcode, which was unavailable.
Follow the
[manual checks](../../docs/compatibility.md#manual-verification) to verify
GUI click delivery, selection, and clipboard behavior on each build.

## WezTerm

The patch uses the default unmodified left-button bindings in local
panes. It adds caret positioning to an eligible single-click release
after the regular selection or link action. A drag or a subsequent
click in a multi-click streak continues through WezTerm's usual
handlers. The first click of a multi-click streak can already have
moved the caret. Modified clicks and application mouse reporting use
the original handlers.

The patched build sets `WEZTERM_ZSH_MOUSE=1` in newly spawned panes.
Open a new local pane in that build and source zsh-mouse with
`ZSH_MOUSE_BACKEND=auto`. The shell reports its edit state using OSC
1337. An unpatched build lacks the capability variable and stays
inactive under `auto`. A custom left mouse binding can take precedence.

The patch adds Rust tests for active-screen row conversion, scrollback
and padding rejection, and the report format. Run them in the WezTerm
checkout with `cargo test --locked -p wezterm-gui prompt_click_tests`.
They passed on macOS arm64 with Rust 1.79.0. The isolated build needed
two compatibility edits for the current macOS SDK in WezTerm's vendored
sources. In `deps/freetype/zlib/zutil.h` and
`deps/freetype/libpng/pngpriv.h`, exclude `__APPLE__` builds from the
classic Mac branches that redefine `fdopen` and include `fp.h`,
respectively. If using `CARGO_TARGET_DIR` with the tagged build,
create `target/debug` in the checkout for its macOS Info.plist copy.

The plugin's PTY tests exercise the shell-side edit state, caret
movement, and restoration on
disable, interrupt, shell exit, and commands that read from the terminal.
GUI gesture and clipboard verification remains pending.

## Alacritty

The patched build sets `ALACRITTY_ZSH_MOUSE=1` in new local shells. With
`ZSH_MOUSE_BACKEND=auto`, ZLE opens and closes the edit session using DEC
private mode 16270. Native text selection and application mouse reporting
continue through the existing handlers. A custom left mouse binding can
take precedence. The first release waits for the terminal's existing
multi-click interval. A second press cancels the pending caret move so
double-click and triple-click use the terminal's selection handlers.
If a printable key arrives first, Alacritty sends the click and the
displayed caret position before the key. ZLE checks that position before
applying the click and replaying the text.

Run `cargo test --locked -p alacritty -p alacritty_terminal` in the
patched checkout. The tests passed on macOS arm64. An additional PTY
test using Alacritty's VT model and terminfo exercised ASCII insertion,
multiline Japanese input, clicks on visible active rows while scrolled,
scrollback rejection, external input, and cleanup on exit.

In the macOS arm64 GUI, an unmodified click before `c` followed by typing
`x` produced `abxcdef`. A plain drag highlighted command output and the
active edit in one selection without moving the caret. These GUI checks
used the earlier click handler. The updated gesture timer and report
passed Rust and PTY tests. A PTY check with Alacritty's VT model exercised
ordered multiline insertion and stale-caret cancellation. GUI verification of the updated behavior,
including clipboard and multi-click selection, remains pending.

## iTerm2

The patched build sets `ITERM_ZSH_MOUSE=1` in local shells. Under `auto`,
the plugin uses the session-local OSC 1337 `zsh_mouse_active` signal.
The terminal handles native selection and only reports eligible clicks
while ZLE is active. The existing Option-click action remains available.
The first release of a multi-click gesture can place the caret before the
terminal receives a second click.

Shell-side PTY tests exercise caret movement, disable, re-enable,
interruption, external input, and cleanup on exit. A standalone AppKit
check using the patch's click logic exercised modifiers, scrollback,
stale geometry, and the session-local report. The full application build
requires Xcode. GUI gesture and clipboard verification remain pending.

## Code - OSS

This patch targets the source of the VS Code Integrated Terminal. Launch a
new local terminal in the patched build on macOS or Linux. The terminal
passes `VSCODE_ZSH_MOUSE_NONCE` to the shell. The plugin uses a validated
OSC 633 signal to open and close the ZLE edit. Existing native selection
and copying use xterm's handlers. The first release of a multi-click
gesture can place the caret. Strict-environment launches and remote
terminals keep their existing behavior. Relaunch a restored terminal
process after reopening the workbench to renew its capability value.

The shell-side PTY suite checks edit state and cleanup. A headless test
using the version of xterm.js pinned by 1.149.0 connected the patched click
handler to a live ZLE and exercised Japanese multiline insertion, viewport
translation, disable, and exit. Mouse events in that test were simulated.
The full application build, GUI selection and clipboard behavior remain
pending. The installed VS Code application requires no changes for the
shell plugin's other backends.

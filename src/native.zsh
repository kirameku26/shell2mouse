# Native prompt clicks leave text selection and other gestures in the terminal.
typeset -g _zsh_mouse_native_ps1='' _zsh_mouse_native_ps2=''
typeset -g _zsh_mouse_original_ps1='' _zsh_mouse_original_ps2=''
typeset -g _zsh_mouse_native_prompt_backend=''

_zsh_mouse_select_backend() {
    case $ZSH_MOUSE_BACKEND in
        sgr) backend=sgr; return 0 ;;
        auto|native) ;;
        *) _zsh_mouse_set_status 'invalid backend (expected auto, native, or sgr)'; return 1 ;;
    esac

    if [[ -z ${TMUX-} && -z ${STY-} ]]; then
        if [[ ${TERM_PROGRAM-} == ghostty ]] && is-at-least 1.3.0 "${TERM_PROGRAM_VERSION:-0}"; then
            backend=ghostty
            return 0
        fi
        if [[ $TERM == xterm-kitty && ${KITTY_WINDOW_ID-} == <1-> ]]; then
            backend=kitty
            [[ ${KITTY_ZSH_MOUSE-} == 1 ]] && backend=kitty-gated
            return 0
        fi
        if [[ ${TERM_PROGRAM-} == WezTerm && ${WEZTERM_PANE-} == <0-> && ${WEZTERM_ZSH_MOUSE-} == 1 ]]; then
            backend=wezterm
            return 0
        fi
        if [[ ${ALACRITTY_WINDOW_ID-} == <0-> && ${ALACRITTY_ZSH_MOUSE-} == 1 ]]; then
            backend=alacritty
            return 0
        fi
        if [[ ${TERM_PROGRAM-} == iTerm.app && -n ${ITERM_SESSION_ID-} &&
              ${ITERM_ZSH_MOUSE-} == 1 && -z ${SSH_TTY-} ]]; then
            backend=iterm2
            return 0
        fi
        local MATCH
        local -a match mbegin mend
        integer MBEGIN MEND
        if [[ ${TERM_PROGRAM-} == vscode && -z ${SSH_TTY-} &&
              ${VSCODE_ZSH_MOUSE_NONCE-} =~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$' ]]; then
            backend=vscode
            return 0
        fi
    fi
    _zsh_mouse_set_status 'native prompt clicks are unavailable for this terminal session'
    return 1
}

_zsh_mouse_native_mark_prompt() {
    local remaining=$1 fallback_options=$2 marker field MATCH
    local start=$'\e]133;' finish=$'\e]133;B'
    local click_options=';click_events=1'
    local pattern=$'\e\\]133;([AN])(;[^\a\e]*)?(\a|\e\\\\)'
    local -a match mbegin mend
    integer MBEGIN MEND
    REPLY=''
    [[ $backend == kitty-gated ]] && click_options+=';click_session=1'

    # Augment existing OSC 133 metadata, including Ghostty's arrow-key hints.
    while [[ $remaining =~ $pattern ]]; do
        marker="$start${match[1]}$click_options"
        for field in "${(@s:;:)match[2]}"; do
            [[ -n $field && $field != click_events=* ]] || continue
            [[ $backend == kitty-gated && $field == click_session=* ]] && continue
            marker+=";$field"
        done
        REPLY+=${remaining[1,MBEGIN-1]}$marker${match[3]}
        remaining=${remaining[MEND+1,-1]}
    done
    if [[ -z $REPLY ]]; then
        REPLY=$'%{\e]133;A'$click_options$fallback_options$'\a%}'
    fi
    REPLY+=$remaining
    if [[ $backend == ghostty && $REPLY != *"$finish"$'\a'* && $REPLY != *"$finish"$'\e\\'* ]]; then
        local trailing_percents=${REPLY##*[^%]}
        if (( ${#trailing_percents} % 2 )); then REPLY+=%; fi
        REPLY+=$'%{\e]133;B\a%}'
    fi
}

_zsh_mouse_native_restore_prompts() {
    if [[ -n $_zsh_mouse_native_ps1 ]]; then
        PS1=${PS1/"$_zsh_mouse_native_ps1"/"$_zsh_mouse_original_ps1"}
    fi
    if [[ -n $_zsh_mouse_native_ps2 ]]; then
        PS2=${PS2/"$_zsh_mouse_native_ps2"/"$_zsh_mouse_original_ps2"}
    fi
    _zsh_mouse_native_ps1='' _zsh_mouse_native_ps2=''
    _zsh_mouse_native_prompt_backend=''
}

_zsh_mouse_native_prepare_prompt() {
    _zsh_mouse_native_restore_prompts
    [[ -o promptpercent && -o promptcr && -o zle && $ZSH_MOUSE_ENABLED == true ]] || return 0
    emulate -L zsh
    local backend REPLY
    if (( _zsh_mouse_blocked )) || ! _zsh_mouse_select_backend || [[ $backend == (sgr|wezterm|alacritty|iterm2|vscode) ]]; then
        return 0
    fi
    _zsh_mouse_original_ps1=$PS1 _zsh_mouse_original_ps2=$PS2
    _zsh_mouse_native_mark_prompt "$PS1" ''
    PS1=$REPLY _zsh_mouse_native_ps1=$REPLY
    _zsh_mouse_native_mark_prompt "$PS2" ';k=s'
    PS2=$REPLY _zsh_mouse_native_ps2=$REPLY
    _zsh_mouse_native_prompt_backend=$backend
}

_zsh_mouse_native_line_init() {
    if [[ $backend == (ghostty|kitty|kitty-gated) ]]; then
        if [[ $prompt_percent != on || $prompt_cr != on ]]; then
            _zsh_mouse_set_status 'native prompt marks require PROMPT_PERCENT and PROMPT_CR'
            return 0
        fi
        if [[ $backend != "$_zsh_mouse_native_prompt_backend" ||
              ( $CONTEXT == start && $PS1 != *"$_zsh_mouse_native_ps1"* ) ||
              ( $CONTEXT == cont && $PS2 != *"$_zsh_mouse_native_ps2"* ) ]]; then
            # A later hook can replace the prompt after precmd. Redraw
            # the new prompt with its own formatting options intact.
            [[ $prompt_subst == on ]] && setopt promptsubst
            [[ $prompt_bang == on ]] && setopt promptbang
            _zsh_mouse_native_prepare_prompt
            if [[ $backend != "$_zsh_mouse_native_prompt_backend" ]] || ! builtin zle .reset-prompt; then
                _zsh_mouse_set_status 'native prompt marker is unavailable for this edit'
                return 0
            fi
        fi
    fi
    local open_edit=''
    case $backend in
        ghostty) _zsh_mouse_reset=$'\e]133;D\a' ;;
        kitty-gated)
            _zsh_mouse_reset=$'\e]133;B;click_events=0\a'
            open_edit=$'\e]133;B;click_events=1\a'
            ;;
        wezterm|iterm2)
            _zsh_mouse_reset=$'\e]1337;SetUserVar=zsh_mouse_active=MA==\a'
            open_edit=$'\e]1337;SetUserVar=zsh_mouse_active=MQ==\a'
            ;;
        alacritty)
            _zsh_mouse_reset=$'\e[?16270l'
            open_edit=$'\e[?16270h'
            ;;
        vscode)
            local edit_signal=$'\e]633;ZshMouse;'$VSCODE_ZSH_MOUSE_NONCE';'
            _zsh_mouse_reset=${edit_signal}$'0\a'
            open_edit=${edit_signal}$'1\a'
            ;;
    esac
    if [[ -n $_zsh_mouse_reset ]]; then
        if ! _zsh_mouse_arm_reset; then
            _zsh_mouse_write "$_zsh_mouse_reset"
            _zsh_mouse_set_status 'ZLE terminal cleanup parameter is unavailable'
            return 0
        fi
    fi
    if [[ -n $open_edit ]] && ! _zsh_mouse_write "$open_edit"; then
        _zsh_mouse_disarm_reset
        _zsh_mouse_set_status 'unable to mark the terminal editing session'
        return 0
    fi
    _zsh_mouse_native_active=1
    _zsh_mouse_last_backend="native (${backend%-gated})"
    [[ $backend == alacritty ]] && _zsh_mouse_ordered_clicks=1
    _zsh_mouse_set_status "active (native ${backend%-gated} prompt clicks)"
}

_zsh_mouse_native_preexec() {
    local backend=$_zsh_mouse_native_prompt_backend
    _zsh_mouse_native_restore_prompts
    [[ $backend == (kitty|kitty-gated) ]] || return 0
    # Kitty stops delivering clicks when it reaches an output mark. Write
    # it on the command's output row to preserve prompt navigation. Its
    # bundled hook adds command metadata of its own when enabled.
    if (( ${preexec_functions[(Ie)_ksi_preexec]} )) && [[ ${functions[_ksi_preexec]-} == *'133;C'* ]]; then
        return 0
    fi
    _zsh_mouse_write $'\e]133;C\a' || _zsh_mouse_set_status 'unable to mark terminal command output'
    return 0
}

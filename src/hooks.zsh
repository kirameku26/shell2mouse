_zsh_mouse_bind() {
    local keymap bindings binding mode suffix
    local -a keys=() reply_modes=(
        "${_zsh_mouse_modes[@]}" "${_zsh_mouse_mode_probe_markers[@]}"
        "${_zsh_mouse_display_modes[@]}" "${_zsh_mouse_geometry_modes[@]}"
    )
    for mode in "${reply_modes[@]}"; do keys+=($'\e[?'${mode}';'); done

    for keymap in emacs viins vicmd main; do
        bindings=$(builtin bindkey -M "$keymap" -p -- $'\e[') || return 1
        for binding in "${(@f)bindings}"; do
            case $binding in
                ('"^[[<'*)
                    [[ $binding == '"^[[<" _zsh_mouse_widget' ]] || return 1
                    ;;
                ('"^[[?'*';'*)
                    suffix=${binding#'"^[[?'}
                    mode=${suffix%%;*}
                    if (( ${reply_modes[(Ie)$mode]} )); then
                        [[ $suffix == "$mode;"'" _zsh_mouse_late_report' ]] || return 1
                    fi
                    ;;
            esac
        done
    done
    for keymap in emacs viins vicmd main; do
        builtin bindkey -M "$keymap" -- "$_zsh_mouse_prefix" _zsh_mouse_widget || return 1
        for binding in "${keys[@]}"; do
            builtin bindkey -M "$keymap" -- "$binding" _zsh_mouse_late_report || return 1
        done
    done
}

_zsh_mouse_line_init() {
    local prompt_percent=$options[promptpercent] prompt_cr=$options[promptcr]
    local prompt_subst=$options[promptsubst] prompt_bang=$options[promptbang]
    emulate -L zsh
    (( _zsh_mouse_mode || _zsh_mouse_native_active )) && return 0
    if [[ $ZSH_MOUSE_ENABLED != true ]]; then
        _zsh_mouse_set_status disabled
        return 0
    fi
    (( _zsh_mouse_blocked )) && return 0
    [[ $CONTEXT == start || $CONTEXT == cont ]] || return 0
    if [[ -z $TERM || $TERM == (dumb|emacs|cons25*|linux) || $KEYMAP == .safe ]]; then
        _zsh_mouse_set_status 'terminal or ZLE display mode is unavailable'
        return 0
    fi
    local replay='' mode backend
    _zsh_mouse_select_backend || return 0
    if [[ $backend != sgr ]]; then
        _zsh_mouse_native_line_init
        return 0
    fi
    local -A mode_states
    integer tracking=1000 attempt=$(( _zsh_mouse_mode_probe_attempt + 1 ))
    {
        if ! _zsh_mouse_read_modes "${_zsh_mouse_mode_probe_markers[attempt]}"; then
            _zsh_mouse_mode_probe_attempt=$attempt
            if (( attempt < ${#_zsh_mouse_mode_probe_markers} )); then
                _zsh_mouse_set_status 'terminal did not answer mouse mode queries. Retrying at the next prompt'
            else
                _zsh_mouse_blocked=1
                _zsh_mouse_set_status 'terminal did not answer mouse mode queries after three prompts'
            fi
            return 0
        fi
    } always {
        if [[ -n $replay ]]; then builtin zle -U "$replay"; fi
    }
    _zsh_mouse_mode_probe_attempt=0
    for mode in "${_zsh_mouse_modes[@]}"; do
        if [[ $mode_states[$mode] == (1|3) ]]; then
            _zsh_mouse_set_status 'mouse mode is already owned by another application'
            return 0
        fi
    done
    if [[ $mode_states[1000] != 2 || $mode_states[1006] != 2 ]]; then
        _zsh_mouse_blocked=1
        _zsh_mouse_set_status 'terminal does not report support for 1000 and 1006'
        return 0
    fi
    if [[ $ZSH_MOUSE_DRAG_SELECT == true && $mode_states[1002] == 2 ]]; then tracking=1002; fi
    _zsh_mouse_reset=$'\e[?'${tracking}$'l\e[?1006l'
    if ! _zsh_mouse_arm_reset; then
        _zsh_mouse_set_status 'ZLE terminal cleanup parameter is unavailable'
        return 0
    fi
    _zsh_mouse_mode=$tracking
    if _zsh_mouse_write $'\e[?1006h\e[?'${tracking}h; then
        _zsh_mouse_last_backend='SGR mouse reporting'
        _zsh_mouse_set_status active
    else
        _zsh_mouse_release
        _zsh_mouse_set_status 'unable to write mouse modes to the terminal'
    fi
    return 0
}

# ZLE always emits the second bracketed-paste string when leaving the
# editor, even on paths where Zsh skips line-finish and zshexit hooks.
_zsh_mouse_arm_reset() {
    if (( ! ${+zle_bracketed_paste} )); then
        typeset -ga zle_bracketed_paste=('' "$_zsh_mouse_reset") || return 1
        _zsh_mouse_added_paste_parameter=1
    else
        [[ ${(t)zle_bracketed_paste} == array* &&
           ${(t)zle_bracketed_paste} != *readonly* ]] || return 1
        (( ${#zle_bracketed_paste} == 2 )) || return 1
        zle_bracketed_paste[2]+=$_zsh_mouse_reset
    fi
}

_zsh_mouse_disarm_reset() {
    if [[ -n $_zsh_mouse_reset && ${zle_bracketed_paste[2]-} == *"$_zsh_mouse_reset" &&
          ${(t)zle_bracketed_paste} == array* && ${(t)zle_bracketed_paste} != *readonly* ]]; then
        if (( _zsh_mouse_added_paste_parameter )) &&
           [[ -z ${zle_bracketed_paste[1]} && ${zle_bracketed_paste[2]} == "$_zsh_mouse_reset" ]]; then
            unset zle_bracketed_paste
        else
            zle_bracketed_paste[2]=${zle_bracketed_paste[2]%"$_zsh_mouse_reset"}
        fi
    fi
    _zsh_mouse_added_paste_parameter=0 _zsh_mouse_reset=''
}

_zsh_mouse_finished() {
    emulate -L zsh
    if (( _zsh_mouse_mode || _zsh_mouse_native_active )); then
        # ZLE has already written its exit string, before its finish hook.
        _zsh_mouse_disarm_reset
        _zsh_mouse_set_status 'ready at the next ZLE prompt'
    fi
    _zsh_mouse_mode=0 _zsh_mouse_native_active=0 _zsh_mouse_pressed=0 _zsh_mouse_clicks=0
    _zsh_mouse_native_recovery_pending=0 _zsh_mouse_ordered_clicks=0
    return 0
}

_zsh_mouse_release() {
    emulate -L zsh
    if [[ -n $_zsh_mouse_reset ]] && (( _zsh_mouse_mode || _zsh_mouse_native_active )); then
        # Dynamic disable runs inside a widget, before ZLE's exit string.
        _zsh_mouse_write "$_zsh_mouse_reset" || return 1
    fi
    _zsh_mouse_finished
}

_zsh_mouse_precmd() {
    # Prompt widgets can call precmd hooks before their reset-prompt. Only
    # finish a session here if the shell has actually left ZLE.
    if ! builtin zle; then _zsh_mouse_finished; fi
    _zsh_mouse_native_prepare_prompt
}

zsh-mouse-run-widget() {
    if (( ! $# )) || ! builtin zle; then
        print -ru2 -- 'Usage inside ZLE: zsh-mouse-run-widget widget [argument ...]'
        return 2
    fi
    if (( ! _zsh_mouse_native_active && ! _zsh_mouse_mode )); then
        builtin zle "$@"
        return $?
    fi

    local native_backend=$_zsh_mouse_native_prompt_backend
    integer native_edit=$_zsh_mouse_native_active
    _zsh_mouse_release || return 1
    {
        if (( native_edit )); then builtin zle -I; fi
        if [[ $native_backend == (ghostty|kitty) ]]; then
            # Start widget output on its own row, so Kitty's output marker
            # does not overwrite the row used by terminal prompt navigation.
            _zsh_mouse_write $'\e]133;C\a' || return 1
        fi
        builtin zle "$@"
    } always {
        if [[ $ZSH_MOUSE_ENABLED == true ]] && builtin zle; then
            if [[ -n $native_backend ]]; then
                _zsh_mouse_native_prepare_prompt
                builtin zle .reset-prompt
            fi
            _zsh_mouse_line_init
        fi
    }
}

_zsh_mouse_setup() {
    emulate -L zsh
    builtin autoload -Uz add-zle-hook-widget add-zsh-hook is-at-least
    builtin zle -N _zsh_mouse_widget &&
        builtin zle -N _zsh_mouse_late_report || return 1
    if ! _zsh_mouse_bind; then
        _zsh_mouse_blocked=1
        _zsh_mouse_set_status 'a mouse key binding is already in use'
    fi
    add-zle-hook-widget line-init _zsh_mouse_line_init &&
        add-zle-hook-widget line-finish _zsh_mouse_finished &&
        add-zsh-hook precmd _zsh_mouse_precmd &&
        add-zsh-hook preexec _zsh_mouse_finished &&
        add-zsh-hook preexec _zsh_mouse_native_preexec &&
        add-zsh-hook zshexit _zsh_mouse_finished
}

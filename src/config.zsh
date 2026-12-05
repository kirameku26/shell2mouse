: ${ZSH_MOUSE_ENABLED=true}
: ${ZSH_MOUSE_BACKEND=auto}
: ${ZSH_MOUSE_DRAG_SELECT=false}
: ${ZSH_MOUSE_DOUBLE_CLICK=false}
: ${ZSH_MOUSE_DEBUG=false}

typeset -gi _zsh_mouse_mode=0 _zsh_mouse_native_active=0 _zsh_mouse_blocked=0 _zsh_mouse_late_cursor=0
typeset -gi _zsh_mouse_late_retry=0
typeset -gi _zsh_mouse_native_recovery_pending=0
typeset -gi _zsh_mouse_ordered_clicks=0
typeset -gi _zsh_mouse_mode_probe_attempt=0
typeset -gi _zsh_mouse_pressed=0 _zsh_mouse_anchor=0 _zsh_mouse_clicks=0
typeset -gi _zsh_mouse_last_col=0 _zsh_mouse_last_row=0
typeset -gF _zsh_mouse_last_time=0
typeset -g _zsh_mouse_last_buffer='' _zsh_mouse_press_buffer=''
typeset -g _zsh_mouse_status='waiting for ZLE' _zsh_mouse_reset=''
typeset -g _zsh_mouse_last_backend=''
typeset -gi _zsh_mouse_added_paste_parameter=0
typeset -gr _zsh_mouse_prefix=$'\e[<'
typeset -gra _zsh_mouse_modes=(9 1000 1001 1002 1003 1005 1006 1015 1016)
typeset -gra _zsh_mouse_mode_probe_markers=(7 12 1049)
typeset -gra _zsh_mouse_display_modes=(25 2026)
typeset -gra _zsh_mouse_geometry_modes=(6 69)

_zsh_mouse_set_status() {
    _zsh_mouse_status=$1
    if [[ $ZSH_MOUSE_DEBUG == true && $1 != (active*|disabled|ready*|waiting*) ]]; then
        # Keep diagnostics out of the editor's display.
        typeset -g _zsh_mouse_debug_status=$1
    fi
    return 0
}

zsh-mouse() {
    emulate -L zsh
    if (( $# > 1 )); then
        print -ru2 -- 'Usage: zsh-mouse {enable|disable|toggle|status|help}'
        return 2
    fi
    local action=${1:-help}
    if [[ $action == toggle ]]; then
        action=enable
        [[ $ZSH_MOUSE_ENABLED == true ]] && action=disable
    fi
    case $action in
        enable)
            ZSH_MOUSE_ENABLED=true
            _zsh_mouse_blocked=0
            _zsh_mouse_mode_probe_attempt=0
            if ! _zsh_mouse_bind; then
                _zsh_mouse_blocked=1
                _zsh_mouse_set_status 'a mouse key binding is already in use'
                return 1
            fi
            _zsh_mouse_set_status 'waiting for ZLE'
            if builtin zle; then
                if (( ! _zsh_mouse_mode && ! _zsh_mouse_native_active )); then
                    _zsh_mouse_native_prepare_prompt
                    if [[ -n $_zsh_mouse_native_prompt_backend ]]; then builtin zle .reset-prompt; fi
                fi
                _zsh_mouse_line_init
            fi
            ;;
        disable)
            ZSH_MOUSE_ENABLED=false
            if ! _zsh_mouse_release; then
                _zsh_mouse_set_status 'unable to release mouse modes until ZLE exits'
                return 1
            fi
            _zsh_mouse_native_restore_prompts
            _zsh_mouse_set_status disabled
            ;;
        status)
            print -r -- "zsh-mouse: enabled=$ZSH_MOUSE_ENABLED, backend=$ZSH_MOUSE_BACKEND, drag=$ZSH_MOUSE_DRAG_SELECT, double-click=$ZSH_MOUSE_DOUBLE_CLICK"
            print -r -- "Terminal: $_zsh_mouse_status"
            if [[ -n $_zsh_mouse_last_backend ]]; then
                print -r -- "Last active backend: $_zsh_mouse_last_backend"
            fi
            if [[ $ZSH_MOUSE_DEBUG == true && -n ${_zsh_mouse_debug_status:-} ]]; then
                print -r -- "Last diagnostic: $_zsh_mouse_debug_status"
            fi
            ;;
        help)
            print -r -- 'Usage: zsh-mouse {enable|disable|toggle|status|help}'
            ;;
        *)
            print -ru2 -- "zsh-mouse: unknown action: $action"
            return 2
            ;;
    esac
    return 0
}

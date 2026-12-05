_zsh_mouse_write() {
    { builtin print -rn -- "$1" >/dev/tty } 2>/dev/null && return 0
    [[ -t 2 ]] && builtin print -rn -u 2 -- "$1"
}

# All readers share the current ZLE queue. The outer widget restores replay
# once, in order, after all of its probes are finished.
_zsh_mouse_read_byte() {
    local -F 6 remaining=$(( deadline - EPOCHREALTIME ))
    if (( remaining <= 0 )); then
        # An event can already be in ZLE's input queue when the shell
        # gets CPU time again. Its bounded reader can finish that frame.
        (( ${1:-0} && (PENDING || KEYS_QUEUED_COUNT) )) || return 1
        remaining=0.001
    fi
    builtin read -rk1 -t "$remaining" byte
}

# Return the next complete CSI, preserving other bytes. Hold only bytes that
# might be the start of a report, and stop after a bounded amount of input.
_zsh_mouse_read_csi() {
    local byte token=''
    skipped=''
    while (( ++read_count <= 512 )) && _zsh_mouse_read_byte; do
        case $token in
            '')
                if [[ $byte == $'\e' ]]; then token=$byte
                else skipped+=$byte
                fi
                ;;
            ($'\e')
                if [[ $byte == '[' ]]; then token+=$byte
                elif [[ $byte == $'\e' ]]; then skipped+=$token
                else skipped+=$token$byte; token=''
                fi
                ;;
            (*)
                if [[ $byte == [@-~] ]]; then
                    packet=$token$byte
                    if [[ $packet == $'\e[200~' ]]; then
                        in_paste=1
                    elif (( ! in_paste )); then
                        return 0
                    fi
                    skipped+=$packet
                    [[ $packet == $'\e[201~' ]] && in_paste=0
                    token=''
                elif [[ $byte == [\ -\?] ]] && (( ${#token} < 32 )); then
                    token+=$byte
                else
                    skipped+=$token
                    token=''
                    if [[ $byte == $'\e' ]]; then token=$byte
                    else skipped+=$byte
                    fi
                fi
                ;;
        esac
    done
    skipped+=$token
    return 1
}

_zsh_mouse_read_modes() {
    setopt localoptions
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.12 ))
    local packet skipped marker_mode=$1 requests=$'\e[?'$1'$p' mode
    local MATCH
    local -a match
    integer MBEGIN MEND read_count=0 in_paste=0 framed=0
    local -a mbegin mend
    local pattern=$'^\e\\[\\?([0-9]{1,4});([0-4])\\$y$'
    for mode in "${_zsh_mouse_modes[@]}"; do requests+=$'\e[?'${mode}'$p'; done
    _zsh_mouse_write "$requests" || return 1
    while _zsh_mouse_read_csi; do
        replay+=$skipped
        if [[ $packet =~ $pattern ]]; then
            if [[ $match[1] == "$marker_mode" ]]; then
                # Reports preceding this fence may belong to an earlier
                # prompt. A new attempt uses a different marker.
                framed=1
                mode_states=()
                continue
            fi
            if (( framed && ${_zsh_mouse_modes[(Ie)$match[1]]} )); then
                mode_states[$match[1]]=$match[2]
                (( ${#mode_states} == ${#_zsh_mouse_modes} )) && return 0
                continue
            fi
        fi
        replay+=$packet
    done
    replay+=$skipped
    return 1
}

_zsh_mouse_resynchronize_cursor() {
    integer marker_mode=7 marker_state=0 cursor_frame_open=0 draining=0
    # This is a barrier only. Its reply comes after earlier position
    # frames on the terminal's output stream, without creating another CPR.
    _zsh_mouse_write $'\e[?7$p' && _zsh_mouse_read_cursor_frame 0 0 1
}

_zsh_mouse_query_cursor() {
    if (( _zsh_mouse_native_recovery_pending )); then
        cursor_resync_attempted=1
        if ! _zsh_mouse_resynchronize_cursor; then
            cursor_report_failed=1
            click_diagnostic='terminal did not answer the cursor recovery barrier'
            return 1
        fi
        _zsh_mouse_native_recovery_pending=0 _zsh_mouse_late_cursor=0 _zsh_mouse_late_retry=0
        _zsh_mouse_set_status 'active (native prompt clicks)'
        if [[ -n $replay ]] || ! _zsh_mouse_layout_current; then
            click_diagnostic='recovered cursor reports. Click superseded by newer input or layout'
            return 1
        fi
        if [[ $ZSH_MOUSE_DEBUG == true ]]; then
            typeset -g _zsh_mouse_debug_status='cursor reports recovered during the same edit'
        fi
    fi
    integer requested=0 marker_mode=1006 cursor_frame_open=0 draining=0
    integer first_marker_state=$(( _zsh_mouse_native_active ? 2 : 1 ))
    integer marker_state=$first_marker_state
    local -A geometry_modes
    if _zsh_mouse_probe_cursor "$@"; then
        _zsh_mouse_validate_cursor_modes
        return $?
    fi
    click_diagnostic='terminal did not provide a usable cursor position report'
    if (( requested )); then _zsh_mouse_late_cursor=$marker_state; fi
    if (( requested )); then
        if [[ -n $replay ]]; then
            click_diagnostic+='. Retry cancelled because input was queued'
        elif ! _zsh_mouse_layout_current; then
            click_diagnostic+='. Retry cancelled because the editing state changed'
        else
            # The distinct marker separates the new reply from the original
            # frame. 1000 is unset during native clicks or 1002 tracking.
            marker_mode=1000
            marker_state=$(( _zsh_mouse_mode == 1000 ? 1 : 2 ))
            cursor_retried=1
            if _zsh_mouse_probe_cursor "$@"; then
                _zsh_mouse_late_cursor=0 _zsh_mouse_late_retry=0
                _zsh_mouse_validate_cursor_modes || return 1
                if [[ $ZSH_MOUSE_DEBUG == true ]]; then
                    typeset -g _zsh_mouse_debug_status='cursor position query recovered after one retry'
                fi
                return 0
            fi
            if (( requested )); then _zsh_mouse_late_retry=$marker_state; fi
            click_diagnostic+=' after one retry'
        fi
    fi
    cursor_report_failed=1
    return 1
}

_zsh_mouse_validate_cursor_modes() {
    if [[ ${geometry_modes[6]-} == (1|3) || ${geometry_modes[69]-} == (1|3) ]]; then
        click_diagnostic='terminal origin or horizontal margin mode is active'
        return 1
    fi
    if [[ -z ${geometry_modes[6]-} || -z ${geometry_modes[69]-} ]]; then
        click_diagnostic='terminal did not confirm cursor coordinate modes'
        return 1
    fi
}

_zsh_mouse_probe_cursor() {
    requested=0
    integer read_display_modes=0
    geometry_modes=()
    # A mode reply and two matching CPRs distinguish a position report
    # from the same bytes emitted by some modified function keys.
    local request=$'\e[?'$marker_mode'$p'$'\e[?6$p\e[?69$p\e[6n\e[6n'
    local begin_display='' end_display=''
    if (( $# )); then
        # Only change a mode whose current state lets us restore it. If
        # synchronization is already active, the probe is already batched.
        if [[ ${display_modes[2026]-} == 2 ]]; then
            begin_display=$'\e[?2026h' end_display=$'\e[?2026l'
        elif [[ ${display_modes[2026]-} != (1|3) && ${display_modes[25]-} == 1 ]]; then
            begin_display=$'\e[?25l' end_display=$'\e[?25h'
        fi
    elif (( complex_layout )); then
        request=$'\e[?2026$p\e[?25$p'$request
        read_display_modes=1
    fi
    # ZLE's exit sequence also needs to restore the display if the editor
    # exits during the probe.
    if [[ -n $end_display &&
          ( ${(t)zle_bracketed_paste} != array* || ${(t)zle_bracketed_paste} == *readonly* ||
            ${zle_bracketed_paste[2]-} != *"$_zsh_mouse_reset" ) ]]; then
        begin_display='' end_display=''
    fi
    {
        if (( $# )); then
            if [[ -n $begin_display ]]; then
                zle_bracketed_paste[2]+=$end_display
                _zsh_mouse_reset+=$end_display
                _zsh_mouse_write "$begin_display" || return 1
            fi
            CURSOR=$1
            builtin zle -R || return 1
        fi
        _zsh_mouse_write "$request" && requested=1
    } always {
        if (( $# )); then
            # The terminal samples the requested position before processing
            # this redraw. Keep the caret at the edit position while waiting.
            CURSOR=$old_cursor
            builtin zle -R
            if [[ -n $end_display ]] && _zsh_mouse_write "$end_display"; then
                zle_bracketed_paste[2]=${zle_bracketed_paste[2]%"$end_display"}
                _zsh_mouse_reset=${_zsh_mouse_reset%"$end_display"}
            fi
        fi
    }
    (( requested )) &&
        _zsh_mouse_read_cursor_frame "$read_display_modes" "$(( _zsh_mouse_native_active && marker_mode == 1006 ))"
}

_zsh_mouse_read_cursor_frame() {
    setopt localoptions
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.12 ))
    local packet skipped candidate='' pending_keys='' MATCH
    local -a match mbegin mend
    integer MBEGIN MEND read_count=0 in_paste=0 framed=$cursor_frame_open
    integer read_display_modes=$1 allow_grace=$2 barrier=${3:-0}
    integer discard_old=$(( barrier || (marker_mode == 1000 && ! draining) ))
    local pattern=$'^\e\\[([0-9]{1,5});([0-9]{1,5})R$'
    local display_pattern=$'^\e\\[\\?(25|2026);([0-4])\\$y$'
    local geometry_pattern=$'^\e\\[\\?(6|69);([0-4])\\$y$'
    local marker=$'\e[?'$marker_mode';'$marker_state'$y'
    local old_marker=$'\e[?1006;'${first_marker_state:-0}'$y'
    local cursor_marker_pattern=$'^\e\\[\\?(1000|1006);([12])\\$y$'
    local recovery_pattern=$'^\e\\[\\?7;[0-4]\\$y$'

    cursor_frame_open=0
    while true; do
        if ! _zsh_mouse_read_csi; then
            # A native click can wait briefly for the original frame if no
            # user input has arrived.
            if (( allow_grace && read_count <= 512 )) && [[ -z $replay$pending_keys$skipped ]]; then
                deadline=$(( EPOCHREALTIME + 0.12 ))
                allow_grace=0
                continue
            fi
            break
        fi
        if (( barrier )) && [[ $packet =~ $recovery_pattern ]]; then
            replay+=$candidate$pending_keys$skipped
            return 0
        elif (( read_display_modes )) && [[ $packet =~ $display_pattern ]]; then
            display_modes[$match[1]]=$match[2]
            if [[ -n $candidate ]]; then pending_keys+=$skipped
            else replay+=$skipped
            fi
        elif (( draining )) && [[ $packet =~ $cursor_marker_pattern ]]; then
            # A missing old reply must not consume the frame that follows it.
            replay+=$candidate$pending_keys$skipped$packet
            return 1
        elif (( barrier )) && [[ $packet =~ $cursor_marker_pattern ]] &&
             { (( match[1] == 1006 && match[2] == _zsh_mouse_late_cursor )) ||
               (( match[1] == 1000 && match[2] == _zsh_mouse_late_retry )); }; then
            replay+=$candidate$pending_keys$skipped
            candidate='' pending_keys=''
            framed=1
        elif [[ $packet == "$marker" || ( $discard_old == 1 && $packet == "$old_marker" ) ]]; then
            replay+=$candidate$pending_keys$skipped
            candidate='' pending_keys=''
            framed=1
            if [[ $packet == "$marker" ]]; then discard_old=0; fi
        elif [[ $packet =~ $geometry_pattern ]]; then
            if (( framed && ! discard_old && ! draining )); then
                geometry_modes[$match[1]]=$match[2]
            fi
            if [[ -n $candidate ]]; then pending_keys+=$skipped
            else replay+=$skipped
            fi
        elif (( framed )) && [[ $packet =~ $pattern ]]; then
            if [[ $packet == "$candidate" ]]; then
                replay+=$pending_keys$skipped
                if (( discard_old )); then
                    candidate='' pending_keys='' framed=0
                    continue
                fi
                row=$(( 10#$match[1] ))
                column=$(( 10#$match[2] ))
                if (( row >= 1 && row <= height && column >= 1 && column <= columns )); then
                    return 0
                fi
                return 1
            fi
            replay+=$candidate$pending_keys$skipped
            candidate=$packet pending_keys=''
        elif [[ -n $candidate ]]; then
            pending_keys+=$skipped$packet
        else
            replay+=$skipped$packet
        fi
    done
    replay+=$candidate$pending_keys$skipped
    cursor_frame_open=$framed
    return 1
}

# A whole response can arrive after the synchronous deadline. Recognize
# only the DECRPM prefixes used by our mode queries.
_zsh_mouse_late_report() {
    emulate -L zsh
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.04 ))
    local byte replay='' state
    integer row column height=$LINES columns=$COLUMNS cursor_frame_open=1 draining=1
    integer marker_mode=1006 marker_state=1
    {
        _zsh_mouse_read_byte || return 0
        replay=$byte
        [[ $byte == [0-4] ]] || return 0
        state=$byte
        _zsh_mouse_read_byte || return 0
        replay+=$byte
        [[ $byte == '$' ]] || return 0
        _zsh_mouse_read_byte || return 0
        replay+=$byte
        [[ $byte == y ]] || return 0
        replay=''
        if (( _zsh_mouse_late_cursor && state == _zsh_mouse_late_cursor )) && [[ $KEYS == $'\e[?1006;' ]]; then
            _zsh_mouse_late_cursor=0
        elif (( _zsh_mouse_late_retry && state == _zsh_mouse_late_retry )) && [[ $KEYS == $'\e[?1000;' ]]; then
            _zsh_mouse_late_retry=0
            marker_mode=1000
        else
            return 0
        fi
        marker_state=$state
        _zsh_mouse_read_cursor_frame 0 0 || :
    } always {
        if [[ -n $replay ]]; then builtin zle -U "$replay"; fi
    }
    return 0
}

# Parse bounded decimal SGR fields before using them in arithmetic.
_zsh_mouse_parse() {
    local MATCH pattern='^([0-9]{1,3});([0-9]{1,5});([0-9]{1,5})([Mm])$'
    local -a match mbegin mend
    integer MBEGIN MEND
    [[ $1 =~ $pattern ]] || return 1
    integer flags=$(( 10#$match[1] ))
    mouse_x=$(( 10#$match[2] ))
    mouse_y=$(( 10#$match[3] ))
    (( flags <= 255 && mouse_x > 0 && mouse_y > 0 )) || return 1
    mouse_button=$(( (flags & 3) + (flags & 192) ))
    mouse_modifiers=$(( flags & 28 ))
    mouse_motion=$(( (flags & 32) != 0 ))
    mouse_release=0
    [[ $match[4] == m ]] && mouse_release=1
    return 0
}

# A deferred native Alacritty click can precede a printable key in the PTY.
_zsh_mouse_parse_ordered_click() {
    (( _zsh_mouse_native_active && _zsh_mouse_ordered_clicks )) || return 1
    local MATCH pattern='^0;([0-9]{1,5});([0-9]{1,5});([0-9]{1,5});([0-9]{1,5})M$'
    local -a match mbegin mend
    integer MBEGIN MEND
    [[ $1 =~ $pattern ]] || return 1
    mouse_x=$(( 10#$match[1] )) mouse_y=$(( 10#$match[2] ))
    mouse_caret_x=$(( 10#$match[3] )) mouse_caret_y=$(( 10#$match[4] ))
    mouse_button=0 mouse_modifiers=0 mouse_motion=0 mouse_release=0
    (( mouse_x > 0 && mouse_y > 0 && mouse_caret_x > 0 && mouse_caret_y > 0 ))
}

_zsh_mouse_read_event() {
    setopt localoptions
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.05 ))
    local byte payload=''
    integer i
    for (( i=0; i<32; ++i )); do
        _zsh_mouse_read_byte 1 || return 1
        case $byte in
            ([0-9]|';') payload+=$byte ;;
            (M|m)
                _zsh_mouse_parse "$payload$byte" || _zsh_mouse_parse_ordered_click "$payload$byte"
                return $?
                ;;
            (*)
                # An interrupted frame must not eat the next key.
                replay+=$byte
                return 1
                ;;
        esac
    done
    return 1
}

_zsh_mouse_select_word() {
    local word_chars=$WORDCHARS
    integer first=$target last=$target length=${#BUFFER}
    (( target < length )) || return 1
    local character=$BUFFER[target+1]
    if [[ $character != [[:alnum:]_] && $word_chars != *"$character"* ]]; then return 1; fi
    while (( first > 0 )); do
        character=$BUFFER[first]
        [[ $character == [[:alnum:]_] || $word_chars == *"$character"* ||
           ( $character == [[:print:]] && ${(m)#character} == 0 ) ]] || break
        (( --first ))
    done
    while (( last < length )); do
        character=$BUFFER[last+1]
        [[ $character == [[:alnum:]_] || $word_chars == *"$character"* ||
           ( $character == [[:print:]] && ${(m)#character} == 0 ) ]] || break
        (( ++last ))
    done
    MARK=$first CURSOR=$last REGION_ACTIVE=1
}

_zsh_mouse_select_line() {
    integer first=$target last=$target length=${#BUFFER}
    while (( first > 0 )) && [[ $BUFFER[first] != $'\n' ]]; do (( --first )); done
    while (( last < length )) && [[ $BUFFER[last+1] != $'\n' ]]; do (( ++last )); done
    MARK=$first CURSOR=$last REGION_ACTIVE=$(( first != last ))
}

_zsh_mouse_paste_queued() {
    setopt localoptions
    unsetopt multibyte
    local marker=$'\e[200~' byte prefix=''
    integer i
    (( PENDING + KEYS_QUEUED_COUNT >= ${#marker} )) || return 1
    local -F deadline=$(( EPOCHREALTIME + 0.01 ))
    for (( i=1; i<=${#marker}; ++i )); do
        _zsh_mouse_read_byte || break
        prefix+=$byte
        [[ $byte == "$marker[i]" ]] || break
    done
    if [[ -n $prefix ]]; then builtin zle -U "$prefix"; fi
    [[ $prefix == "$marker" ]]
}

_zsh_mouse_handle_event() {
    integer target cursor_report_failed=0 cursor_retried=0 cursor_resync_attempted=0
    local click_diagnostic
    (( mouse_button == 0 )) || return 0
    if (( _zsh_mouse_native_active && (mouse_modifiers || mouse_release || mouse_motion) )); then
        return 0
    fi
    if (( mouse_release )); then
        _zsh_mouse_pressed=0
        return 0
    fi
    if (( mouse_modifiers & 24 )); then
        _zsh_mouse_pressed=0 _zsh_mouse_clicks=0
        return 0
    fi
    if (( mouse_motion )); then
        (( _zsh_mouse_pressed && _zsh_mouse_mode == 1002 )) || return 0
        [[ $BUFFER == "$_zsh_mouse_press_buffer" ]] || return 0
    else
        _zsh_mouse_pressed=0
    fi
    # If a paste already follows the event, let ZLE read it directly
    # without a screen redraw or terminal replies on the same stream.
    if _zsh_mouse_paste_queued; then
        if [[ $ZSH_MOUSE_DEBUG == true ]]; then
            typeset -g _zsh_mouse_debug_status='click superseded by queued paste'
        fi
        return 0
    fi
    if ! _zsh_mouse_hit_test; then
        _zsh_mouse_clicks=0
        if (( cursor_report_failed )); then
            if (( _zsh_mouse_native_active && ! cursor_resync_attempted )); then
                _zsh_mouse_native_recovery_pending=1
                click_diagnostic+='. The next click will check the terminal again'
            else
                _zsh_mouse_release
            fi
            _zsh_mouse_set_status "$click_diagnostic"
        elif [[ $ZSH_MOUSE_DEBUG == true ]]; then
            typeset -g _zsh_mouse_debug_status=$click_diagnostic
        fi
        return 0
    fi
    if (( _zsh_mouse_native_active || cursor_retried )) && [[ -n $replay ]] &&
       { (( ! mouse_caret_x || cursor_retried || cursor_resync_attempted )) || [[ $replay == *[^[:print:]]* ]]; }; then
        if [[ $ZSH_MOUSE_DEBUG == true ]]; then
            typeset -g _zsh_mouse_debug_status='click superseded by queued input'
        fi
        return 0
    fi
    if [[ $KEYMAP == vicmd ]]; then
        (( REGION_ACTIVE == 0 && ! mouse_motion && ! mouse_modifiers )) || return 0
        if (( target == ${#BUFFER} && target > 0 )); then
            # Let Vi's own end-of-line widget respect combining characters.
            CURSOR=$target
            builtin zle .vi-end-of-line
        else
            CURSOR=$target
        fi
        return 0
    fi

    if (( mouse_motion )); then
        MARK=$_zsh_mouse_anchor CURSOR=$target REGION_ACTIVE=$(( MARK != CURSOR ))
        _zsh_mouse_clicks=0
        return 0
    fi
    if (( mouse_modifiers & 4 )); then
        if (( ! REGION_ACTIVE )); then MARK=$CURSOR; fi
        CURSOR=$target REGION_ACTIVE=$(( MARK != CURSOR ))
        _zsh_mouse_clicks=0
        return 0
    fi

    CURSOR=$target REGION_ACTIVE=0
    _zsh_mouse_anchor=$target
    _zsh_mouse_pressed=1
    _zsh_mouse_press_buffer=$BUFFER
    if (( !_zsh_mouse_native_active )) && [[ $ZSH_MOUSE_DOUBLE_CLICK == true ]]; then
        local -F now=$EPOCHREALTIME
        if (( now - _zsh_mouse_last_time <= 0.35 &&
              mouse_x == _zsh_mouse_last_col && mouse_y == _zsh_mouse_last_row )) &&
           [[ $BUFFER == "$_zsh_mouse_last_buffer" ]]; then
            (( ++_zsh_mouse_clicks ))
        else
            _zsh_mouse_clicks=1
        fi
        _zsh_mouse_last_time=$now _zsh_mouse_last_col=$mouse_x _zsh_mouse_last_row=$mouse_y
        _zsh_mouse_last_buffer=$BUFFER
        case $_zsh_mouse_clicks in
            (2) _zsh_mouse_select_word || : ;;
            (3) _zsh_mouse_select_line; _zsh_mouse_clicks=0 ;;
        esac
    fi
    return 0
}

_zsh_mouse_widget() {
    local combine_setting=$options[combiningchars] multibyte_setting=$options[multibyte]
    local single_line_setting=$options[singlelinezle]
    emulate -L zsh
    [[ $combine_setting == off ]] && unsetopt combiningchars
    [[ $multibyte_setting == off ]] && unsetopt multibyte
    [[ $single_line_setting == on ]] && setopt singlelinezle
    local replay=''
    integer mouse_x mouse_y mouse_button mouse_modifiers mouse_motion mouse_release
    integer mouse_caret_x=0 mouse_caret_y=0
    {
        if _zsh_mouse_read_event && (( _zsh_mouse_mode || _zsh_mouse_native_active )) && [[ $ZSH_MOUSE_ENABLED == true ]]; then
            _zsh_mouse_handle_event
        fi
    } always {
        if [[ -n $replay ]]; then builtin zle -U "$replay"; fi
    }
    return 0
}

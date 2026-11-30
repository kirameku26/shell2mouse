_zsh_mouse_write() {
    { builtin print -rn -- "$1" >/dev/tty } 2>/dev/null && return 0
    [[ -t 2 ]] && builtin print -rn -u 2 -- "$1"
}

# All readers share the current ZLE queue. The outer widget restores replay
# once, in order, after all of its probes are finished.
_zsh_mouse_read_byte() {
    local -F 6 remaining=$(( deadline - EPOCHREALTIME ))
    (( remaining > 0 )) || return 1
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

_zsh_mouse_parse_cell_size() {
    local MATCH pattern=$'^\e\\[6;([0-9]{1,4});([0-9]{1,4})t$'
    local -a match mbegin mend
    integer MBEGIN MEND
    [[ $1 =~ $pattern ]] || return 1
    cell_height=$(( 10#$match[1] ))
    cell_width=$(( 10#$match[2] ))
    return 0
}

_zsh_mouse_read_modes() {
    setopt localoptions
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.12 ))
    local packet skipped requests='' mode
    local MATCH
    local -a match
    integer MBEGIN MEND read_count=0 in_paste=0
    local -a mbegin mend
    local pattern=$'^\e\\[\\?([0-9]{1,4});([0-4])\\$y$'
    integer query_geometry=0
    if (( _zsh_mouse_pixel_capability == 0 )) && [[ -z $TMUX && -z $STY ]]; then
        query_geometry=1
        requests=$'\e[16t'
    fi
    for mode in "${_zsh_mouse_modes[@]}"; do requests+=$'\e[?'${mode}'$p'; done
    _zsh_mouse_write "$requests" || return 1
    while _zsh_mouse_read_csi; do
        replay+=$skipped
        if [[ $packet =~ $pattern && ${_zsh_mouse_modes[(Ie)$match[1]]} != 0 ]]; then
            mode_states[$match[1]]=$match[2]
        elif (( ! query_geometry )) || ! _zsh_mouse_parse_cell_size "$packet"; then
            replay+=$packet
        fi
        if (( ${#mode_states} == ${#_zsh_mouse_modes} )); then
            if (( ! query_geometry || (cell_width && cell_height) )) ||
               [[ $mode_states[1016] != 2 ]]; then
                return 0
            fi
        fi
    done
    replay+=$skipped
    (( ${#mode_states} == ${#_zsh_mouse_modes} ))
}

_zsh_mouse_query_cursor() {
    local requests=''
    if [[ ${1-} == pixels ]]; then requests=$'\e[16t'; fi
    # A mode reply and two matching CPRs distinguish a position report
    # from the same bytes emitted by some modified function keys.
    if _zsh_mouse_write "$requests"$'\e[?'${_zsh_mouse_encoding}$'$p\e[6n\e[6n' &&
       _zsh_mouse_read_cursor_frame 0 "$_zsh_mouse_encoding" "${1-}"; then
        return 0
    fi
    cursor_report_failed=1
    _zsh_mouse_late_cursor=$_zsh_mouse_encoding
    return 1
}

_zsh_mouse_read_cursor_frame() {
    setopt localoptions
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.12 ))
    local packet skipped candidate='' pending_keys='' MATCH
    local -a match mbegin mend
    integer MBEGIN MEND read_count=0 in_paste=0 framed=$1 have_position=0
    local pattern=$'^\e\\[([0-9]{1,5});([0-9]{1,5})R$'
    local marker=$'\e[?'${2}';1$y'

    while _zsh_mouse_read_csi; do
        if [[ ${3-} == pixels ]] && _zsh_mouse_parse_cell_size "$packet"; then
            if [[ -n $candidate ]]; then pending_keys+=$skipped
            else replay+=$skipped
            fi
            (( have_position && cell_height && cell_width )) && return 0
        elif [[ $packet == "$marker" ]]; then
            replay+=$candidate$pending_keys$skipped
            candidate='' pending_keys=''
            framed=1
        elif (( framed && ! have_position )) && [[ $packet =~ $pattern ]]; then
            if [[ $packet == "$candidate" ]]; then
                replay+=$pending_keys$skipped
                row=$(( 10#$match[1] ))
                column=$(( 10#$match[2] ))
                (( row >= 1 && row <= height && column >= 1 && column <= columns )) || return 1
                [[ ${3-} != pixels ]] && return 0
                (( cell_height && cell_width )) && return 0
                # The terminal may answer the size request on another queue.
                have_position=1
                candidate='' pending_keys=''
                continue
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
    (( have_position ))
}

# A whole response can arrive after the synchronous deadline. Recognize
# only the DECRPM prefixes used by our mode queries.
_zsh_mouse_late_report() {
    emulate -L zsh
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.04 ))
    local byte replay='' state
    integer row column height=$LINES columns=$COLUMNS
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
        if (( _zsh_mouse_late_cursor && state == 1 )) &&
           [[ $KEYS == $'\e[?'"$_zsh_mouse_late_cursor"';' ]]; then
            integer encoding=$_zsh_mouse_late_cursor
            _zsh_mouse_late_cursor=0
            _zsh_mouse_read_cursor_frame 1 "$encoding" || :
        fi
    } always {
        if [[ -n $replay ]]; then builtin zle -U "$replay"; fi
    }
    return 0
}

# Parse bounded decimal SGR fields before using them in arithmetic.
_zsh_mouse_parse() {
    local MATCH pattern='^([0-9]{1,3});(-?[0-9]{1,5});(-?[0-9]{1,5})([Mm])$'
    local -a match mbegin mend
    integer MBEGIN MEND
    [[ $1 =~ $pattern ]] || return 1
    [[ $match[2] != -* && $match[3] != -* ]] || return 1
    integer flags=$(( 10#$match[1] ))
    mouse_x=$(( 10#$match[2] ))
    mouse_y=$(( 10#$match[3] ))
    (( flags <= 255 && (_zsh_mouse_encoding == 1016 || (mouse_x > 0 && mouse_y > 0)) )) || return 1
    mouse_button=$(( (flags & 3) + (flags & 192) ))
    mouse_modifiers=$(( flags & 28 ))
    mouse_motion=$(( (flags & 32) != 0 ))
    mouse_release=0
    [[ $match[4] == m ]] && mouse_release=1
    return 0
}

_zsh_mouse_read_event() {
    setopt localoptions
    unsetopt multibyte
    local -F deadline=$(( EPOCHREALTIME + 0.05 ))
    local byte payload=''
    integer i
    for (( i=0; i<32; ++i )); do
        _zsh_mouse_read_byte || return 1
        case $byte in
            ([0-9]|';'|'-') payload+=$byte ;;
            (M|m) _zsh_mouse_parse "$payload$byte"; return $? ;;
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
    integer first=$clicked_offset last=$clicked_offset length=${#BUFFER}
    (( clicked_offset < length )) || return 1
    local character=$BUFFER[clicked_offset+1]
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
    integer first=$clicked_offset last=$clicked_offset length=${#BUFFER}
    while (( first > 0 )) && [[ $BUFFER[first] != $'\n' ]]; do (( --first )); done
    while (( last < length )) && [[ $BUFFER[last+1] != $'\n' ]]; do (( ++last )); done
    MARK=$first CURSOR=$last REGION_ACTIVE=$(( first != last ))
}

_zsh_mouse_handle_event() {
    integer target clicked_offset cursor_report_failed=0
    (( mouse_button == 0 )) || return 0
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
    if ! _zsh_mouse_hit_test; then
        _zsh_mouse_clicks=0
        if (( cursor_report_failed )); then
            _zsh_mouse_release
            _zsh_mouse_blocked=1
            _zsh_mouse_set_status 'terminal did not provide a usable cursor position report'
        elif [[ $ZSH_MOUSE_DEBUG == true ]]; then
            typeset -g _zsh_mouse_debug_status='click outside editable cells or display could not be mapped'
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
    if [[ $ZSH_MOUSE_DOUBLE_CLICK == true ]]; then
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
    emulate -L zsh
    [[ $combine_setting == off ]] && unsetopt combiningchars
    [[ $multibyte_setting == off ]] && unsetopt multibyte
    local replay=''
    integer mouse_x mouse_y mouse_button mouse_modifiers mouse_motion mouse_release
    {
        if _zsh_mouse_read_event && (( _zsh_mouse_mode )) && [[ $ZSH_MOUSE_ENABLED == true ]]; then
            _zsh_mouse_handle_event
        fi
    } always {
        if [[ -n $replay ]]; then builtin zle -U "$replay"; fi
    }
    return 0
}

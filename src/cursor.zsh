# Layout rows are zero-based and columns are one-based. Cursor offsets are
# ZLE character indices. Only editable cells and the final caret are mapped.
_zsh_mouse_layout() {
    local text=$1 character following key
    integer columns=$2 row=0 column=$3 i=1 length=${#1} offset cell code
    integer character_width character_splittable cells j next_tab
    integer pixel_width=${cell_width:-1} pixel_offset=${mouse_pixel_offset:-0}
    while (( i <= length )); do
        character=$text[i]
        offset=$(( i - 1 ))
        j=$(( i + 1 ))
        if [[ $character == $'\n' ]]; then
            key="$row,$column"
            layout_cells[$key]=$offset
            layout_rows[i]=$row
            layout_columns[i]=$column
            (( ++row ))
            column=1
        else
            if [[ $character == $'\t' ]]; then
                next_tab=$(( ((column - 1) | 7) + 2 ))
                cells=$(( next_tab - column ))
                if (( next_tab > columns )); then cells=$(( columns - column + 1 )); fi
            else
                printf -v code '%d' "'$character"
                # Zero-width format controls can trigger terminal grapheme
                # shaping that differs from the ZLE version's cell model.
                if (( code == 0x200d || code == 0x20e3 ||
                      (code >= 0xfe00 && code <= 0xfe0f) ||
                      (code >= 0x1f1e6 && code <= 0x1f1ff) ||
                      (code >= 0x1f3fb && code <= 0x1f3ff) ||
                      (code >= 0xe0020 && code <= 0xe007f) )); then
                    return 1
                fi
                _zsh_mouse_character "$character" "$code"
                cells=$character_width
                if (( ! character_splittable && cells > columns - column + 1 )); then
                    (( ++row ))
                    column=1
                fi
                if (( ! character_splittable && combine )); then
                    while (( j <= length )); do
                        following=$text[j]
                        [[ $following == [[:print:]] && ${(m)#following} == 0 ]] || break
                        printf -v code '%d' "'$following"
                        if (( code == 0x200d || code == 0x20e3 ||
                              (code >= 0xfe00 && code <= 0xfe0f) ||
                              (code >= 0xe0020 && code <= 0xe007f) )); then
                            return 1
                        fi
                        (( ++j ))
                    done
                fi
            fi
            layout_rows[i]=$row
            layout_columns[i]=$column
            for (( cell=0; cell<cells; ++cell )); do
                key="$row,$column"
                layout_cells[$key]=$offset
                if (( 2 * (cell * pixel_width + pixel_offset) >= cells * pixel_width )); then
                    layout_after[$key]=$(( j - 1 ))
                fi
                if (( ++column > columns )); then
                    (( ++row ))
                    column=1
                fi
            done
        fi
        # ZLE treats an attached combining sequence as a single glyph.
        while (( ++i < j )); do
            layout_rows[i]=${layout_rows[offset+1]}
            layout_columns[i]=${layout_columns[offset+1]}
        done
        (( row < height - 1 )) || return 1
    done
    key="$row,$column"
    layout_cells[$key]=$length
    layout_rows[length+1]=$row
    layout_columns[length+1]=$column
    return 0
}

_zsh_mouse_suffix_fits() {
    integer end_row=$1 end_col=$2
    local -A layout_cells layout_after
    local -a layout_rows layout_columns
    _zsh_mouse_layout "$suffix" "$columns" "$end_col" &&
        (( origin_row + end_row + layout_rows[${#suffix}+1] <= height &&
           end_row + layout_rows[${#suffix}+1] < height - 1 ))
}

_zsh_mouse_hit_test() {
    integer old_cursor=$CURSOR columns=$COLUMNS height=$LINES
    integer row=0 column=0 origin_row origin_col end_index sample sample_row sample_col
    integer combine=0 cell_width=1 cell_height=1 mouse_pixel_offset=0 pixel_base=1
    local text=$BUFFER suffix=$POSTDISPLAY key geometry=''
    local -A layout_cells layout_after
    local -a layout_rows layout_columns
    [[ -o combiningchars ]] && combine=1
    (( columns >= 4 && columns <= 10000 && height >= 3 && height <= 10000 &&
       ${#text} <= 4096 )) || return 1
    if (( _zsh_mouse_encoding == 1016 )); then
        geometry=pixels
        cell_width=0 cell_height=0
    else
        (( mouse_x <= columns && mouse_y <= height )) || return 1
    fi
    [[ $KEYMAP != menuselect && $KEYMAP != isearch ]] || return 1

    {
        # Capture the sample before probing the origin to detect a shifted
        # viewport. When already at the origin, use an end-of-buffer sample.
        # ZLE can defer its normal redisplay while more events are queued.
        builtin zle -R || return 1
        _zsh_mouse_query_cursor "$geometry" || return 1
        if [[ $geometry == pixels ]]; then
            # Xterm and WezTerm count from one. Ghostty, Kitty, and
            # the xterm.js browser mouse path count pixels from zero.
            if [[ ${TERM_PROGRAM:l} == (ghostty|kitty|vscode) || $TERM == xterm-kitty ]]; then
                pixel_base=0
            fi
            (( cell_width && cell_height && mouse_x >= pixel_base && mouse_y >= pixel_base )) || return 1
            mouse_pixel_offset=$(( (mouse_x - pixel_base) % cell_width ))
            mouse_x=$(( (mouse_x - pixel_base) / cell_width + 1 ))
            mouse_y=$(( (mouse_y - pixel_base) / cell_height + 1 ))
            (( mouse_x <= columns && mouse_y <= height )) || return 1
        fi
        sample=$old_cursor
        if (( sample )); then
            sample_row=$row sample_col=$column
            CURSOR=0
            builtin zle -R || return 1
            _zsh_mouse_query_cursor || return 1
        fi
        origin_row=$row origin_col=$column
        _zsh_mouse_layout "$text" "$columns" "$origin_col" || return 1
        end_index=$(( ${#text} + 1 ))
        (( origin_row + layout_rows[end_index] <= height )) || return 1

        # A suggestion or other postdisplay text can also affect the viewport.
        # Count its cells separately while retaining only editable hit cells.
        if [[ -n $suffix ]]; then
            _zsh_mouse_suffix_fits "$layout_rows[end_index]" "$layout_columns[end_index]" || return 1
        fi
        if (( ! sample && end_index > 1 )); then
            sample=$(( end_index - 1 ))
            # Vi command mode can clamp the cursor to a real character.
            if [[ $KEYMAP == vicmd ]]; then (( --sample )); fi
            if (( sample )); then
                CURSOR=$sample
                builtin zle -R || return 1
                _zsh_mouse_query_cursor || return 1
                sample_row=$row sample_col=$column
            fi
        fi
        if (( sample )); then
            (( sample_row == origin_row + layout_rows[sample+1] &&
               sample_col == layout_columns[sample+1] )) || return 1
        fi
        [[ $BUFFER == "$text" && $POSTDISPLAY == "$suffix" ]] || return 1
        (( COLUMNS == columns && LINES == height )) || return 1
        key="$(( mouse_y - origin_row )),$mouse_x"
        [[ -n ${layout_cells[$key]-} ]] || return 1
        clicked_offset=${layout_cells[$key]}
        target=$clicked_offset
        if [[ $KEYMAP != vicmd ]]; then target=${layout_after[$key]-$clicked_offset}; fi
    } always {
        if [[ $BUFFER == "$text" ]]; then CURSOR=$old_cursor; fi
    }
}

# Layout rows are zero-based and columns are one-based. Cursor offsets are
# ZLE character indices. Only editable cells and the final caret are mapped.
_zsh_mouse_layout() {
    local text=$1 character following key
    integer columns=$2 row=0 column=$3 flat=0 allow_overflow=0 measure=0
    integer i=1 length=${#1} offset cell code
    integer character_width character_splittable cells j next_tab
    case ${4:-screen} in
        single-line) flat=1 ;;
        overflow) allow_overflow=1 ;;
        measure) measure=1 ;;
    esac
    while (( i <= length )); do
        character=$text[i]
        offset=$(( i - 1 ))
        j=$(( i + 1 ))
        if [[ $character == $'\n' ]]; then
            cells=$(( flat ? 2 : 0 ))  # Single-line ZLE renders backslash-n.
        elif [[ $character == $'\t' ]]; then
            next_tab=$(( ((column - 1) | 7) + 2 ))
            cells=$(( next_tab - column ))
            # A tab that wraps leaves a caret before the break, without
            # filling the rest of the row with editable spaces.
            if (( ! flat && next_tab > columns )); then cells=0; fi
        else
            printf -v code '%d' "'$character"
            # The single-line renderer can leave the caret at the start
            # of the display for a cursor on an attached combining base.
            if (( flat && combine )) && [[ ${(m)#character} == 0 ]]; then return 1; fi
            _zsh_mouse_character "$character" "$code"
            # ZLE outputs a visible ASCII escape for an unattached
            # zero-width character. Only literal glyphs can reshape.
            if (( ! character_splittable && code > 127 )) &&
               _zsh_mouse_width_changing_codepoint "$code"; then
                return 1
            fi
            cells=$character_width
            if (( ! flat && ! measure && ! character_splittable && cells > columns - column + 1 )); then
                (( ++row ))
                column=1
            fi
            if (( ! character_splittable && combine )) && [[ $character == [[:graph:]] ]]; then
                while (( j <= length )); do
                    following=$text[j]
                    [[ ${(m)#following} == 0 && $following != $'\0' ]] || break
                    (( ! flat )) || return 1
                    printf -v code '%d' "'$following"
                    if [[ $following != [[:print:]] ]] || _zsh_mouse_width_changing_codepoint "$code"; then
                        return 1
                    fi
                    (( ++j ))
                done
            fi
        fi
        layout_rows[i]=$row
        layout_columns[i]=$column
        if (( measure )); then
            (( column += cells ))
        elif (( ! cells )); then
            key="$row,$column"
            layout_cells[$key]=$offset
            (( ++row ))
            column=1
        else
            for (( cell=0; cell<cells; ++cell )); do
                key="$row,$column"
                layout_cells[$key]=$offset
                if (( ++column > columns && ! flat )); then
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
        (( flat || allow_overflow || measure || row < height - 1 )) || return 1
    done
    if (( ! measure )); then
        key="$row,$column"
        layout_cells[$key]=$length
    fi
    layout_rows[length+1]=$row
    layout_columns[length+1]=$column
    return 0
}

_zsh_mouse_layout_current() {
    (( _zsh_mouse_mode || _zsh_mouse_native_active )) &&
    [[ $ZSH_MOUSE_ENABLED == true && $BUFFER == "$text" && $PREDISPLAY == "$prefix" && $POSTDISPLAY == "$suffix" &&
       $PS1 == "$layout_ps1" && $PS2 == "$layout_ps2" &&
       $RPROMPT == "$layout_rprompt" && $RPS2 == "$layout_rps2" ]] &&
        (( COLUMNS == columns && LINES == height && CURSOR == old_cursor ))
}

_zsh_mouse_single_line_offset() {
    click_diagnostic='click outside the visible single-line edit'
    (( mouse_y == row && mouse_x <= last_column )) || return 1
    integer start_column after_display
    if (( complex_layout )); then
        click_diagnostic='unable to validate the single-line character layout'
        _zsh_mouse_layout "$text" "$columns" 1 single-line || return 1
        integer cursor_cell=$(( layout_columns[end_index] ))
        # Single-line ZLE places its on-character cursor on the last cell.
        if (( old_cursor < end_index - 1 )); then
            cursor_cell=$(( layout_columns[old_cursor+2] - 1 ))
        fi
        start_column=$(( column - cursor_cell + 1 ))
        after_display=$(( start_column + layout_columns[end_index] - 1 + ${#suffix} ))
        # ZLE's continuation markers can cut across display cells of a glyph.
        (( start_column > 0 && after_display <= last_column + 1 )) || return 1
    else
        start_column=$(( column - old_cursor ))
        after_display=$(( start_column + ${#text} + ${#suffix} ))
    fi
    click_diagnostic='click outside the visible single-line edit'
    if (( mouse_x == 1 && start_column <= 1 )); then
        # The left marker can replace the first buffer cell. The start
        # is unambiguous at column one only with an empty prompt and prefix.
        (( start_column == 1 )) && [[ -z $layout_prompt && -z $prefix ]] || return 1
    fi
    # ZLE replaces the last display cell with its right continuation marker.
    (( mouse_x < last_column || after_display <= last_column + 1 )) || return 1
    if (( complex_layout )); then
        local key="0,$(( mouse_x - start_column + 1 ))"
        offset=${layout_cells[$key]:--1}
    else
        offset=$(( mouse_x - start_column ))
    fi
}

_zsh_mouse_prefix_may_span_rows() {
    [[ $prefix == *[^[:print:]]* ]] || (( ${(m)#prefix} >= $1 ))
}

_zsh_mouse_multiline_offset() {
    local first_line=${edit_and_suffix%%$'\n'*} key
    local -A layout_cells
    local -a layout_rows layout_columns
    integer base_offset=0 start_column=1 index anchor_row bottom_row require_fit=0
    [[ $1 == visible ]] && require_fit=1
    if (( old_cursor > ${#first_line} )); then
        # Restart layout at a logical line boundary. Earlier display rows
        # cannot affect the widths or tab stops after an explicit newline.
        base_offset=$(( ${#first_line} + 1 ))
    elif (( ! old_cursor )); then
        start_column=$column
    elif [[ $first_line != *[^\ -~]* ]]; then
        start_column=$(( (column - 1 - old_cursor) % columns ))
        (( start_column < 0 )) && (( start_column += columns ))
        (( ++start_column ))
    else
        click_diagnostic='unable to locate the first line of the edit'
        [[ $first_line != *[^[:print:]]* ]] || return 1
        _zsh_mouse_layout "$first_line" "$columns" 1 measure || return 1
        # After a wrap, the caret column cannot be greater than the
        # total width of the glyphs preceding it. A positive difference
        # establishes the starting column without probing the prompt.
        start_column=$(( column - layout_columns[old_cursor+1] + 1 ))
        (( start_column >= 1 )) || return 1
        # Clipping the tail can shift the terminal grid independently
        # of the logical caret row when the first line has wide glyphs.
        require_fit=1
    fi
    _zsh_mouse_layout "${edit_and_suffix[base_offset+1,-1]}" "$columns" "$start_column" overflow || return 1
    index=$(( old_cursor - base_offset + 1 ))
    (( column == layout_columns[index] )) || return 1
    anchor_row=$(( row - layout_rows[index] ))
    bottom_row=$(( anchor_row + layout_rows[display_end_index-base_offset] ))
    # For a short edit, only use the direct path when this part of the
    # layout fits below the current caret. Otherwise validate by sampling.
    (( ! require_fit || bottom_row <= height )) || return 1
    click_diagnostic='click outside the rendered part of the edit'
    # The editor can replace its first and last visible rows with
    # overflow indicators. A row above the known anchor is ambiguous.
    (( mouse_y >= anchor_row )) || return 1
    if (( mouse_y == 1 )); then
        (( anchor_row == 1 && ! base_offset )) &&
            ! _zsh_mouse_prefix_may_span_rows "$start_column" || return 1
    fi
    if (( mouse_y == height && bottom_row > height )); then
        return 1
    fi
    key="$(( mouse_y - anchor_row )),$mouse_x"
    # The layout covers this row. A missing cell is a known miss, so
    # there is no reason to try another probe at the start of the edit.
    offset=-1
    if (( ${+layout_cells[$key]} )); then
        offset=$(( base_offset + layout_cells[$key] ))
    fi
}

_zsh_mouse_wrapped_candidate() {
    integer start_column=$1 first=1 cell_limit available=$(( columns - $1 + 1 ))
    integer caret_line=0 click_line first_row last column_delta cursor_column boundary
    local -a row_starts
    while true; do
        row_starts+=( "$first" )
        if (( first <= caret_glyph )); then caret_line=${#row_starts}; fi
        cell_limit=$(( glyph_columns[first] + available ))
        (( cell_limit > last_cell )) && break
        # If the limit cuts a wide glyph, the lookup maps to its first
        # cell and the entire glyph starts on the next row.
        boundary=${glyph_by_cell[cell_limit]}
        first=$boundary
        available=$columns
    done
    cursor_column=$(( glyph_columns[caret_glyph] - glyph_columns[row_starts[caret_line]] + 1 ))
    (( caret_line == 1 )) && (( cursor_column += start_column - 1 ))
    (( cursor_column == column )) || return 1

    first_row=$(( row - caret_line + 1 ))
    click_line=$(( mouse_y - first_row + 1 ))
    candidate=-1
    (( click_line >= 1 && click_line <= ${#row_starts} )) || return 0
    # A trailing continuation marker can cause the terminal to scroll
    # unexpectedly when ZLE replaces part of a wide character. The caret
    # report alone cannot establish the visible grid in that case.
    if (( first_row + ${#row_starts} - 1 > height )); then return 0; fi
    if (( mouse_y == 1 )); then
        (( first_row == 1 )) && ! _zsh_mouse_prefix_may_span_rows "$start_column" || return 0
    fi
    first=${row_starts[click_line]}
    column_delta=$(( mouse_x - 1 ))
    if (( click_line == 1 )); then (( column_delta -= start_column - 1 )); fi
    (( column_delta >= 0 )) || return 0
    cell_limit=$(( glyph_columns[first] + column_delta ))
    last=${row_starts[click_line+1]:-$glyph_count}
    (( cell_limit < glyph_columns[last] ||
        (click_line == ${#row_starts} && cell_limit == glyph_columns[last]) )) || return 0
    boundary=${glyph_by_cell[cell_limit]}
    candidate=${glyph_offsets[boundary]}
}

_zsh_mouse_scrolled_wrapped_offset() {
    integer i width last_cell=0 glyph_count=0 caret_glyph=0
    integer start_column first_column=1 final_column=$columns candidate
    local -a glyph_columns glyph_offsets glyph_by_cell
    # Measure glyphs without wrapping. A shared flat cell identifies the
    # base of a combining sequence and all of its attached characters.
    click_diagnostic='unable to measure the wrapped glyphs'
    _zsh_mouse_layout "$edit_and_suffix" "$columns" 1 measure || return 1
    for (( i=1; i<=display_end_index; ++i )); do
        width=$(( layout_columns[i] - last_cell ))
        if (( width )); then
            (( width <= 2 )) || return 1
            last_cell=${layout_columns[i]}
            # The second cell of a wide glyph still belongs to that glyph.
            if (( width == 2 )); then glyph_by_cell+=( "$glyph_count" ); fi
            (( ++glyph_count ))
            glyph_by_cell+=( "$glyph_count" )
            glyph_columns+=( "$last_cell" )
            glyph_offsets+=( "$(( i - 1 ))" )
        fi
        if (( i == old_cursor + 1 )); then caret_glyph=$glyph_count; fi
    done
    # A first glyph at column one may have wrapped because the prompt
    # left just one cell. Otherwise its report gives the starting column.
    if (( caret_glyph == 1 && (column != 1 || glyph_columns[2] != 3) )); then
        first_column=$column final_column=$column
    fi
    offset=-2
    for (( start_column=first_column; start_column<=final_column; ++start_column )); do
        _zsh_mouse_wrapped_candidate "$start_column" || continue
        if (( offset != -2 && offset != candidate )); then
            click_diagnostic='wrapped layout has conflicting offsets for this click'
            return 1
        fi
        offset=$candidate
    done
    if (( offset == -2 )); then
        click_diagnostic='cursor report does not match the wrapped layout'
    elif (( offset == -1 )); then
        click_diagnostic='click outside the rendered part of the wrapped edit'
    fi
    (( offset >= 0 ))
}

_zsh_mouse_hit_test() {
    integer old_cursor=$CURSOR columns=$COLUMNS height=$LINES
    integer row=0 column=0 origin_row origin_col sample sample_row sample_col
    integer first_cell end_cell display_end_index end_index offset
    integer combine=0 complex_layout=0 single_line=0 last_column=$COLUMNS
    local text=$BUFFER prefix=$PREDISPLAY suffix=$POSTDISPLAY key
    local edit_and_suffix=$BUFFER$POSTDISPLAY line_breaks
    local layout_ps1=$PS1 layout_ps2=$PS2 layout_rprompt=$RPROMPT layout_rps2=$RPS2
    local layout_prompt=$PS1
    local -A layout_cells display_modes
    local -a layout_rows layout_columns
    [[ -o combiningchars ]] && combine=1
    click_diagnostic='unsupported terminal geometry'
    (( columns >= 4 && columns <= 10000 && height >= 1 && height <= 10000 )) || return 1
    click_diagnostic='click outside terminal geometry'
    (( mouse_x <= columns && mouse_y <= height )) || return 1
    click_diagnostic='mouse editing is inactive in this keymap'
    [[ $KEYMAP != menuselect && $KEYMAP != isearch ]] || return 1

    if builtin zmodload zsh/termcap 2>/dev/null; then
        [[ -o singlelinezle || -z ${termcap[up]-} ]] && single_line=1
        [[ ${termcap[am]-} == yes ]] && (( --last_column ))
    elif [[ -o singlelinezle ]] || (( height < 3 )); then
        click_diagnostic='single-line terminal display capabilities are unavailable'
        return 1
    fi
    (( height < 3 )) && single_line=1
    [[ $CONTEXT == cont ]] && layout_prompt=$PS2
    [[ $edit_and_suffix == *[^\ -~]* ]] && complex_layout=1
    if (( complex_layout && ! single_line )); then line_breaks=${edit_and_suffix//[^$'\n']/}; fi
    if (( single_line )); then
        # Tab stops depend on the hidden prompt width in single-line mode.
        local printable=${text//$'\n'/}
        if [[ $printable == *[^[:print:]]* || $prefix$suffix == *[^\ -~]* ]]; then
            click_diagnostic='single-line mouse positioning cannot map a tab, control character, or complex display text'
            return 1
        fi
    fi
    click_diagnostic='buffer exceeds the complex layout limit'
    (( ! complex_layout || ${#edit_and_suffix} <= 4096 )) || return 1
    # ZLE can defer its normal redisplay while more events are queued.
    click_diagnostic='unable to redraw ZLE for the cursor query'
    builtin zle -R && _zsh_mouse_query_cursor || return 1
    if (( mouse_caret_x && (mouse_caret_x != column || mouse_caret_y != row) )); then
        click_diagnostic='the displayed caret changed before the ordered click could be applied'
        return 1
    fi
    end_index=$(( ${#text} + 1 ))
    display_end_index=$(( ${#edit_and_suffix} + 1 ))
    click_diagnostic='editable buffer layout could not be validated'
    if (( single_line )); then
        _zsh_mouse_single_line_offset || return 1
    elif (( ! complex_layout )); then
        # Printable ASCII uses one cell per character, including across
        # soft wraps. The suggestion can extend the rendered area.
        first_cell=$(( (row - 1) * columns + column - 1 - old_cursor ))
        end_cell=$(( first_cell + display_end_index - 1 ))
        # A short printable edit cannot scroll off either end of the
        # screen by itself. A claim that it did needs a separate anchor.
        if (( display_end_index - 1 < (height - 1) * columns )); then
            (( first_cell >= 0 && end_cell < columns * height )) || return 1
        fi
        click_diagnostic='click on a possible ZLE continuation marker'
        if (( mouse_y == 1 && first_cell < columns )); then
            (( first_cell >= 0 )) && ! _zsh_mouse_prefix_may_span_rows "$(( first_cell + 1 ))" || return 1
        fi
        if (( mouse_y == height && end_cell >= columns * height )); then
            return 1
        fi
        offset=$(( (mouse_y - 1) * columns + mouse_x - 1 - first_cell ))
    elif (( ${#line_breaks} >= height - 1 ||
            (${#line_breaks} && ${(m)#edit_and_suffix} >= columns * height) )); then
        _zsh_mouse_multiline_offset overflow || return 1
    elif [[ -n $line_breaks ]] && _zsh_mouse_multiline_offset visible; then
        # A known logical line boundary can locate the target without
        # moving the caret to the start of the buffer.
        :
    elif [[ $edit_and_suffix != *[^[:print:]]* ]] &&
        (( ${(m)#edit_and_suffix} >= (height - 1) * columns )); then
        # The usual two samples cannot validate a layout this tall, even
        # if every glyph fits without padding and the prompt is empty.
        _zsh_mouse_scrolled_wrapped_offset || return 1
    else
        if (( old_cursor )); then
            sample=$old_cursor sample_row=$row sample_col=$column
            _zsh_mouse_query_cursor 0 || return 1
            origin_row=$row origin_col=$column
        else
            origin_row=$row origin_col=$column
            sample=$(( end_index - 1 ))
            # Vi command mode can clamp the cursor to a real character.
            if [[ $KEYMAP == vicmd ]]; then (( --sample )); fi
            if (( sample > 0 )); then
                _zsh_mouse_query_cursor "$sample" || return 1
                sample_row=$row sample_col=$column
            fi
        fi
        # A wide glyph in a suggestion can move ZLE's displayed end caret
        # to the next row. Validate the cursor against the full render.
        _zsh_mouse_layout "$edit_and_suffix" "$columns" "$origin_col" || return 1
        (( origin_row + layout_rows[display_end_index] <= height )) || return 1
        if (( mouse_y == 1 && origin_row == 1 )); then
            ! _zsh_mouse_prefix_may_span_rows "$origin_col" || return 1
        fi
        if (( sample )); then
            (( sample_row == origin_row + layout_rows[sample+1] &&
               sample_col == layout_columns[sample+1] )) || return 1
        fi
        key="$(( mouse_y - origin_row )),$mouse_x"
        offset=${layout_cells[$key]:--1}
    fi

    click_diagnostic='editing state changed during the cursor query'
    _zsh_mouse_layout_current || return 1
    click_diagnostic='click outside the editable buffer'
    (( offset >= 0 && offset < end_index )) || return 1
    # A same-line suggestion occupies the otherwise clickable final cell.
    if (( offset == end_index - 1 )) &&
       [[ -n $suffix && $suffix[1] != $'\n' ]]; then
        return 1
    fi
    target=$offset
}

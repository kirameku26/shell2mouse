emulate -L zsh
setopt extendedglob
typeset -i failures=0 assertions=0
typeset here=${0:A:h}
source "$here/../src/unicode.zsh"
source "$here/../src/cursor.zsh"
source "$here/../src/mouse.zsh"

assert_equal() {
    (( ++assertions ))
    if [[ $1 != "$2" ]]; then
        print -ru2 -- "$3: expected ${(qqq)2}, got ${(qqq)1}"
        (( ++failures ))
    fi
}

test_mouse_parser() {
    integer mouse_x mouse_y mouse_button mouse_modifiers mouse_motion mouse_release
    local payload

    _zsh_mouse_parse '004;00012;00003M'
    assert_equal "$?" 0 'decimal report'
    assert_equal "$mouse_button,$mouse_x,$mouse_y,$mouse_modifiers,$mouse_motion,$mouse_release" \
        '0,12,3,4,0,0' 'shift-left press'
    _zsh_mouse_parse '57;120;9M'
    assert_equal "$mouse_button,$mouse_x,$mouse_y,$mouse_modifiers,$mouse_motion,$mouse_release" \
        '1,120,9,24,1,0' 'alt-control middle drag'
    _zsh_mouse_parse '0;12;3m'
    assert_equal "$mouse_button,$mouse_release" '0,1' 'left release'
    _zsh_mouse_parse '65;1;1M'
    assert_equal "$mouse_button" 65 'wheel down'
    _zsh_mouse_parse '128;1;1M'
    assert_equal "$mouse_button" 128 'extra button'

    for payload in '' '0;1;1' '0;0;1M' '0;1;0M' '256;1;1M' '0;-1;2M' \
        '0;123456;1M' '0;1;1Mextra' '0;$(exit);1M' '0;1;1;2M' $'0;1;1M\n'; do
        _zsh_mouse_parse "$payload"
        assert_equal "$?" 1 "rejected report ${(qqq)payload}"
    done
}

test_layout() {
    integer height=10 combine=1
    local -A layout_cells
    local -a layout_rows layout_columns

    _zsh_mouse_layout $'ab\ncd' 10 4
    assert_equal "$?" 0 'multiline layout'
    assert_equal "${layout_cells[0,4]},${layout_cells[1,2]},${layout_cells[1,3]}" \
        '0,4,5' 'characters and final caret'
    assert_equal "${layout_cells[0,1]-}" '' 'prompt cell is outside the buffer'
    layout_cells=() layout_rows=() layout_columns=()
    _zsh_mouse_layout 'abcde日x' 10 5
    assert_equal "${layout_cells[0,10]-}" '' 'wide character wrap padding'
    assert_equal "${layout_cells[1,1]},${layout_cells[1,2]},${layout_cells[1,3]}" \
        '5,5,6' 'both cells of a Japanese character'
    layout_cells=() layout_rows=() layout_columns=()
    _zsh_mouse_layout $'e\u0301\t🐈' 16 4
    assert_equal "${layout_cells[0,4]},${layout_cells[0,7]},${layout_cells[0,9]},${layout_cells[0,10]}" \
        '0,2,3,3' 'combining accent, tab, and emoji'
    _zsh_mouse_layout 'x👍🏽' 16 4
    assert_equal "$?" 1 'literal emoji modifier can change layout'
    _zsh_mouse_layout 'x🇯🇵' 16 4
    assert_equal "$?" 1 'literal regional indicators can change layout'
    _zsh_mouse_layout $'x☺\ufe0f' 16 4
    assert_equal "$?" 1 'an attached variation selector can change layout'
    combine=0
    layout_cells=() layout_rows=() layout_columns=()
    _zsh_mouse_layout $'x👩\u200d💻' 16 4
    assert_equal "$?" 0 'escape rendering leaves the emoji separated'
    assert_equal "${layout_cells[0,7]},${layout_cells[0,12]},${layout_cells[0,13]}" \
        '2,2,3' 'escape cells map to the joiner'
    _zsh_mouse_layout $'1\n2\n3\n4\n5\n6\n7\n8\n9\n10' 16 4
    assert_equal "$?" 1 'layout reaching the viewport limit'
}

test_mouse_parser
test_layout
print -r -- "$assertions assertions, $failures failures"
(( ! failures ))

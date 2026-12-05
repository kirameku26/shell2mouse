# Mirror the ZLE width rules for rendered buffer characters. A positive-width
# base can carry trailing zero-width printable combining characters.
_zsh_mouse_character() {
    local character=$1
    integer code=$2
    character_width=${(m)#character}
    character_splittable=0
    if (( code < 32 || (code >= 127 && code <= 159) )); then
        character_width=2
        character_splittable=1
    elif [[ $character != [[:print:]] ]] || (( character_width == 0 )); then
        character_width=6
        (( code > 65535 )) && character_width=10
        character_splittable=1
    fi
    return 0
}

# When sent literally, these code points can change the terminal's cell
# layout independently of ZLE's per-character widths.
_zsh_mouse_width_changing_codepoint() {
    (( $1 == 0x200d || $1 == 0x20e3 ||
       ($1 >= 0xfe00 && $1 <= 0xfe0f) ||
       ($1 >= 0x1f1e6 && $1 <= 0x1f1ff) ||
       ($1 >= 0x1f3fb && $1 <= 0x1f3ff) ||
       ($1 >= 0xe0020 && $1 <= 0xe007f) ))
}

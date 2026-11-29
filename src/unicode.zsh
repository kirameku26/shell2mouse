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

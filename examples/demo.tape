# The README demo: a check fails on an unexplained breaking change, the
# team's know-how explains it, and the same check passes.
#
# Record from the repository root, with specprism on PATH:
#   vhs examples/demo.tape        (https://github.com/charmbracelet/vhs)

Output examples/demo.gif

Set Shell "bash"
Set FontSize 15
Set Width 1440
Set Height 500
Set Padding 24
Set Theme "Catppuccin Mocha"
Set TypingSpeed 35ms

Hide
Type "cd examples && export PS1='$ ' && set -o pipefail && clear"
Enter
Show

Type "# v1 -> v2 of an API: may it ship?"
Enter
Sleep 600ms
Type `specprism check catalog_v1.yaml catalog_v2.yaml | head -17; echo "exit $?"`
Enter
Sleep 5s

Type "clear"
Enter
Type "# status -> availability was a deliberate rename. Write down why:"
Enter
Sleep 600ms
Type "grep -A4 'id: product-status-renamed' catalog.knowhow.yaml"
Enter
Sleep 4s

Type "clear"
Enter
Type "# Same check, with the team's know-how:"
Enter
Sleep 600ms
Type `specprism check catalog_v1.yaml catalog_v2.yaml --knowhow catalog.knowhow.yaml | head -19; echo "exit $?"`
Enter
Sleep 7s

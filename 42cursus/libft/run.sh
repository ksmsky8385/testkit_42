#!/bin/sh
set -eu

usage()
{
    printf 'Usage: %s [libft-project-root]\n' "${0##*/}"
    printf 'Run from the libft project root or pass its path. Tests all three mandatory parts.\n'
}

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    -*) usage >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then
    usage >&2
    exit 2
fi

tester=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
project=$(CDPATH='' cd -- "${1:-.}" && pwd)

if [ ! -f "$project/Makefile" ] || [ ! -f "$project/libft.h" ]; then
    printf 'Makefile and libft.h are required in %s\n' "$project" >&2
    exit 2
fi

compiler=${CC:-cc}
for tool in make "$compiler" valgrind; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        printf 'Required command not found: %s\n' "$tool" >&2
        exit 2
    fi
done

scratch=$(mktemp -d "${TMPDIR:-/tmp}/libft-test.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

printf '\n=== Build libft.a ===\n'
make -C "$project"
printf '\n=== Compile test main ===\n'
"$compiler" -Wall -Wextra -Werror -g -I "$project" \
    "$tester/main.c" "$project/libft.a" -o "$scratch/libft_test"

printf '\n=== Run tests under Valgrind ===\n'
valgrind --leak-check=full --show-leak-kinds=all \
    --errors-for-leak-kinds=all --error-exitcode=99 "$scratch/libft_test"

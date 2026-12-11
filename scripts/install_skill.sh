#!/bin/sh
set -eu

case ${1-} in
    codex) default_dir=$HOME/.agents/skills ;;
    claude) default_dir=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills ;;
    opencode) default_dir=${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills ;;
    kimi) default_dir=${KIMI_CODE_HOME:-$HOME/.kimi-code}/skills ;;
    *)
        printf '%s\n' '用法：sh scripts/install_skill.sh codex|claude|opencode|kimi [Skills 目录]' >&2
        exit 2
        ;;
esac
if [ "$#" -gt 2 ]; then
    printf '%s\n' '最多指定一个 Skills 目录。' >&2
    exit 2
fi

source_dir=$(CDPATH='' cd -P "$(dirname "$0")/.." && pwd)
skills_dir=${2:-$default_dir}
mkdir -p "$skills_dir"
skills_dir=$(CDPATH='' cd -P "$skills_dir" && pwd)
destination=$skills_dir/github-fork-sync
if [ -d "$destination" ] && [ "$(CDPATH='' cd -P "$destination" && pwd)" = "$source_dir" ]; then
    printf '%s\n' '安装位置指向项目源目录，请选择另一个 Skills 目录。' >&2
    exit 2
fi

lock_dir=$skills_dir/.github-fork-sync.install.lock
if ! mkdir "$lock_dir"; then
    printf '无法取得安装锁：%s\n' "$lock_dir" >&2
    exit 1
fi
staging_dir=''
trap 'if [ -n "$staging_dir" ]; then rm -rf "$staging_dir"; fi; rmdir "$lock_dir"' 0
trap 'exit 1' HUP INT TERM
staging_dir=$(mktemp -d "$skills_dir/.github-fork-sync.XXXXXX")

mkdir "$staging_dir/scripts" "$staging_dir/agents"
cp "$source_dir/LICENSE" "$staging_dir/"
cp "$source_dir/agents/openai.yaml" "$staging_dir/agents/"
cp "$source_dir/scripts/github_fork_sync.sh" "$source_dir/scripts/github_fork_sync.py" "$staging_dir/scripts/"

if [ "$1" = codex ]; then
    cp "$source_dir/SKILL.md" "$staging_dir/"
else
    # These clients use a frontmatter extension. Keep the source file standard.
    awk 'NR == 1 { print; print "disable-model-invocation: true"; next } { print }' \
        "$source_dir/SKILL.md" > "$staging_dir/SKILL.md"
fi

if [ -e "$destination" ] || [ -L "$destination" ]; then
    mkdir -p "$destination/scripts" "$destination/agents"
    cp "$staging_dir/LICENSE" "$destination/"
    cp "$staging_dir/agents/openai.yaml" "$destination/agents/"
    cp "$staging_dir/scripts/github_fork_sync.sh" "$staging_dir/scripts/github_fork_sync.py" "$destination/scripts/"
    mv -f "$staging_dir/SKILL.md" "$destination/SKILL.md"
else
    mv "$staging_dir" "$destination"
    staging_dir=''
fi

printf '已安装 github-fork-sync：%s\n' "$destination"

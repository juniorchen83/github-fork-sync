#!/bin/sh
set -u

usage() {
    printf '%s\n' '用法：github_fork_sync.sh setup [--assist]' >&2
    printf '%s\n' '      github_fork_sync.sh check [--repo owner/name ...] [--expect-account LOGIN] [--json]' >&2
    printf '%s\n' '      github_fork_sync.sh sync --confirm --expect-account LOGIN --repo owner/name [--repo owner/name ...] [--json]' >&2
    printf '%s\n' '      github_fork_sync.sh confirm-upstream --expect-account LOGIN --binding owner/name=FORK_ID:UPSTREAM_ID [--binding ...] [--json]' >&2
    printf '%s\n' '直接运行本脚本无参数时默认 setup；skill 入口的无参数引导流程见 SKILL.md。未知参数退出 2。' >&2
}

resolve_script_path() {
    resolved_script=$1
    link_count=0
    while [ -L "$resolved_script" ]; do
        link_count=$((link_count + 1))
        [ "$link_count" -le 40 ] || return 1
        link_dir=$(CDPATH='' cd -P "$(dirname "$resolved_script")" 2>/dev/null && pwd) || return 1
        link_target=$(readlink "$resolved_script" 2>/dev/null) || return 1
        case $link_target in
            /*) resolved_script=$link_target ;;
            *) resolved_script=$link_dir/$link_target ;;
        esac
    done
    RESOLVED_SCRIPT=$resolved_script
}

case $0 in
    */*) SCRIPT_PATH=$0 ;;
    *) SCRIPT_PATH=$(command -v "$0" 2>/dev/null || printf '%s' "$0") ;;
esac

SKILL_DIR=''
if resolve_script_path "$SCRIPT_PATH" &&
    SCRIPT_DIR=$(CDPATH='' cd -P "$(dirname "$RESOLVED_SCRIPT")" 2>/dev/null && pwd); then
    case ${SCRIPT_DIR##*/} in
        scripts) SKILL_DIR=$(dirname "$SCRIPT_DIR") ;;
        *) SKILL_DIR=$SCRIPT_DIR ;;
    esac
fi

# Older Kimi Code installs may provide only the directory as a fallback.
if [ -n "${KIMI_SKILL_DIR-}" ] &&
    { [ -z "$SKILL_DIR" ] || [ ! -r "${SKILL_DIR%/}/scripts/github_fork_sync.py" ]; }; then
    SKILL_DIR=$KIMI_SKILL_DIR
fi
if [ -z "$SKILL_DIR" ]; then
    printf '%s\n' '无法定位 Skill 目录。请用已安装的脚本路径运行，或检查软链接目标。' >&2
    exit 2
fi
PY_SCRIPT="${SKILL_DIR%/}/scripts/github_fork_sync.py"

validate_repo_value() {
    repo_value=$1
    case $repo_value in
        */*) ;;
        *) return 1 ;;
    esac
    repo_owner=${repo_value%%/*}
    repo_rest=${repo_value#*/}
    repo_name=${repo_rest%%/*}
    [ -n "$repo_owner" ] && [ -n "$repo_name" ] && [ "$repo_rest" = "$repo_name" ]
}

validate_account_value() {
    account_value=$1
    [ -n "$account_value" ] || return 1
    case $account_value in
        *[[:space:]/]*) return 1 ;;
    esac
    return 0
}

EXPECT_ACCOUNT=''
EXPECT_ACCOUNT_SET=0

validate_binding_value() {
    case $1 in
        *=*:*) ;;
        *) return 1 ;;
    esac
    validate_repo_value "${1%%=*}" || return 1
    binding_ids=${1#*=}
    fork_id=${binding_ids%%:*}
    upstream_id=${binding_ids#*:}
    case $fork_id in
        ''|0*|*[!0-9]*) return 1 ;;
    esac
    case $upstream_id in
        ''|0*|*[!0-9]*) return 1 ;;
    esac
    [ "${#fork_id}" -le 20 ] && [ "${#upstream_id}" -le 20 ]
}

validate_operation_args() {
    binding_set=0
    repo_set=0
    confirmed=0
    while [ "$#" -gt 0 ]; do
        case $1 in
            --json)
                shift
                ;;
            --repo)
                [ "$mode" != 'confirm-upstream' ] || return 1
                [ "$#" -ge 2 ] || return 1
                validate_repo_value "$2" || return 1
                repo_set=1
                shift 2
                ;;
            --repo=*)
                [ "$mode" != 'confirm-upstream' ] || return 1
                validate_repo_value "${1#--repo=}" || return 1
                repo_set=1
                shift
                ;;
            --confirm)
                [ "$mode" = 'sync' ] || return 1
                confirmed=1
                shift
                ;;
            --binding)
                [ "$mode" = 'confirm-upstream' ] && [ "$#" -ge 2 ] || return 1
                validate_binding_value "$2" || return 1
                binding_set=1
                shift 2
                ;;
            --binding=*)
                [ "$mode" = 'confirm-upstream' ] || return 1
                validate_binding_value "${1#--binding=}" || return 1
                binding_set=1
                shift
                ;;
            --expect-account)
                [ "$#" -ge 2 ] || return 1
                validate_account_value "$2" || return 1
                EXPECT_ACCOUNT=$2
                EXPECT_ACCOUNT_SET=1
                shift 2
                ;;
            --expect-account=*)
                account_value=${1#--expect-account=}
                validate_account_value "$account_value" || return 1
                EXPECT_ACCOUNT=$account_value
                EXPECT_ACCOUNT_SET=1
                shift
                ;;
            *)
                return 1
                ;;
        esac
    done
    case $mode in
        confirm-upstream)
            [ "$binding_set" -eq 1 ] && [ "$EXPECT_ACCOUNT_SET" -eq 1 ] || return 1
            ;;
        sync)
            if [ "$confirmed" -ne 1 ] || [ "$EXPECT_ACCOUNT_SET" -ne 1 ] || [ "$repo_set" -ne 1 ]; then
                printf '%s\n' '请先用 check 核对范围。sync 需要 --confirm、--expect-account 和至少一个 --repo。' >&2
                return 1
            fi
            ;;
    esac
    return 0
}

mode=setup
assist=0
if [ "$#" -gt 0 ]; then
    mode=$1
    shift
    case $mode in
        setup)
            if [ "$#" -gt 0 ]; then
                if [ "$#" -eq 1 ] && [ "$1" = "--assist" ]; then
                    assist=1
                else
                    usage
                    exit 2
                fi
            fi
            ;;
        check|sync|confirm-upstream)
            if ! validate_operation_args "$@"; then
                usage
                exit 2
            fi
            ;;
        *)
            usage
            exit 2
            ;;
    esac
fi

detect_package_manager() {
    python_install='官方安装：https://www.python.org/downloads/'
    gh_install='官方安装：https://cli.github.com/'
    if command -v brew >/dev/null 2>&1; then
        python_install='brew install python'
        gh_install='brew install gh'
    elif command -v apt-get >/dev/null 2>&1; then
        python_install='sudo apt-get update && sudo apt-get install -y python3'
        gh_install='sudo apt-get update && sudo apt-get install -y gh'
    elif command -v dnf >/dev/null 2>&1; then
        python_install='sudo dnf install -y python3'
        gh_install='sudo dnf install -y gh'
    elif command -v yum >/dev/null 2>&1; then
        python_install='sudo yum install -y python3'
        gh_install='sudo yum install -y gh'
    elif command -v pacman >/dev/null 2>&1; then
        python_install='sudo pacman -S --needed python'
        gh_install='sudo pacman -S --needed gh'
    elif command -v apk >/dev/null 2>&1; then
        python_install='sudo apk add python3'
        gh_install='sudo apk add gh'
    elif command -v zypper >/dev/null 2>&1; then
        python_install='sudo zypper install -y python3'
        gh_install='sudo zypper install -y gh'
    fi
}

check_os_shell() {
    os_name=$(uname -s 2>/dev/null || printf '%s' unknown)
    if [ -n "${BASH_VERSION-}" ]; then
        shell_desc="Bash $BASH_VERSION"
    elif [ -n "${ZSH_VERSION-}" ]; then
        shell_desc="Zsh $ZSH_VERSION"
    elif [ -n "${KSH_VERSION-}" ]; then
        shell_desc="Ksh $KSH_VERSION"
    else
        shell_desc='POSIX sh'
    fi
    case $os_name in
        Darwin|Linux)
            os_status='通过'
            os_evidence="${os_name}；${shell_desc}；脚本使用 POSIX sh 语法"
            os_fix='无需处理'
            os_assist='无需协助'
            ;;
        MINGW*|MSYS*|CYGWIN*)
            os_status='通过'
            os_evidence="${os_name}；${shell_desc}；可在 Git Bash/MSYS/Cygwin 的 POSIX 环境运行"
            os_fix='无需处理'
            os_assist='无需协助'
            ;;
        Windows_NT|Windows)
            os_status='待确认'
            os_evidence="${os_name}；原生 Windows 不能直接运行 POSIX sh"
            os_fix='请在 Git Bash 或 WSL 中运行；WSL：https://learn.microsoft.com/windows/wsl/install'
            os_assist='可指导切换环境'
            ;;
        *)
            os_status='待确认'
            os_evidence="${os_name}；${shell_desc}；无法确认 POSIX sh 支持"
            os_fix='确认系统提供 POSIX sh；参考 https://pubs.opengroup.org/onlinepubs/9699919799/utilities/V3_sh.html'
            os_assist='可指导排查'
            ;;
    esac
}

check_python() {
    if command -v python3 >/dev/null 2>&1; then
        py_path=$(command -v python3 2>/dev/null)
        py_output=$(python3 --version 2>&1)
        py_rc=$?
        py_version=$(printf '%s\n' "$py_output" | sed -n '1p')
        if [ "$py_rc" -eq 0 ]; then
            py_version_number=''
            case $py_version in
                'Python '*) py_version_number=${py_version#Python } ;;
            esac
            py_major=''
            py_minor=''
            case $py_version_number in
                *.*)
                    py_major=${py_version_number%%.*}
                    py_rest=${py_version_number#*.}
                    py_minor=${py_rest%%[!0-9]*}
                    ;;
            esac
            py_parse_ok=0
            case $py_major in
                ''|*[!0-9]*) ;;
                *)
                    case $py_minor in
                        ''|*[!0-9]*) ;;
                        *) py_parse_ok=1 ;;
                    esac
                    ;;
            esac
            if [ "$py_parse_ok" -ne 1 ]; then
                python_status='缺失'
                python_evidence="无法解析 Python 版本：${py_version}；需要 Python 3.9+；$py_path"
                python_fix="${python_install}；请安装或升级到 Python 3.9+（官方：https://www.python.org/downloads/）"
                python_assist='可协助安装或升级（须逐项确认；无包管理器时仅指导）'
            else
                py_version_ok=0
                if [ "$py_major" -gt 3 ]; then
                    py_version_ok=1
                elif [ "$py_major" -eq 3 ] && [ "$py_minor" -ge 9 ]; then
                    py_version_ok=1
                fi
                if [ "$py_version_ok" -eq 1 ]; then
                    python_status='通过'
                    python_evidence="${py_version}；$py_path"
                    python_fix='无需处理'
                    python_assist='无需协助'
                else
                    python_status='缺失'
                    python_evidence="${py_version}；需要 Python 3.9+；$py_path"
                    python_fix="${python_install}；请升级到 Python 3.9+（官方：https://www.python.org/downloads/）"
                    python_assist='可协助升级（须逐项确认；无包管理器时仅指导）'
                fi
            fi
        else
            python_status='缺失'
            python_evidence="python3 --version 退出码 ${py_rc}；需要 Python 3.9+；$py_path"
            python_fix="${python_install}；请安装或修复 Python 3.9+（官方：https://www.python.org/downloads/）"
            python_assist='可协助安装或修复（须逐项确认；无包管理器时仅指导）'
        fi
    else
        python_status='缺失'
        python_evidence='未找到 python3；需要 Python 3.9+'
        python_fix="${python_install}；请安装 Python 3.9+（官方：https://www.python.org/downloads/）"
        python_assist='可协助安装（须逐项确认；无包管理器时仅指导）'
    fi
}

check_gh() {
    if command -v gh >/dev/null 2>&1; then
        gh_path=$(command -v gh 2>/dev/null)
        gh_output=$(gh --version 2>/dev/null)
        gh_rc=$?
        if [ "$gh_rc" -eq 0 ]; then
            gh_version=$(printf '%s\n' "$gh_output" | sed -n '1p')
            gh_status='通过'
            gh_evidence="${gh_version}；$gh_path"
            gh_fix='无需处理'
            gh_assist='无需协助'
        else
            gh_status='缺失'
            gh_evidence="gh --version 退出码 ${gh_rc}；$gh_path"
            gh_fix="$gh_install"
            gh_assist='可协助安装或修复（须逐项确认；无包管理器时仅指导）'
        fi
    else
        gh_status='缺失'
        gh_evidence='未找到 gh'
        gh_fix="$gh_install"
        gh_assist='可协助安装（须逐项确认；无包管理器时仅指导）'
    fi
}

check_auth() {
    if [ "$gh_status" != '通过' ]; then
        auth_status='缺失'
        auth_evidence='gh 不可用，无法检查登录状态'
        auth_fix='先安装 gh，再由用户本人运行 gh auth login；https://cli.github.com/manual/gh_auth_login'
        auth_assist='可指导；登录必须由用户本人交互完成'
        return
    fi
    gh auth status >/dev/null 2>&1
    auth_rc=$?
    if [ "$auth_rc" -eq 0 ]; then
        auth_status='通过'
        auth_evidence='gh auth status 退出码 0（原始输出已抑制）'
        auth_fix='无需处理'
        auth_assist='无需协助'
    else
        auth_status='缺失'
        auth_evidence="gh auth status 退出码 ${auth_rc}（原始输出已抑制）"
        auth_fix='由用户本人在终端运行 gh auth login 并完成网页授权；https://cli.github.com/manual/gh_auth_login'
        auth_assist='可指导；登录必须由用户本人交互完成'
    fi
}

check_api_user() {
    github_login=''
    if [ "$gh_status" != '通过' ]; then
        api_status='缺失'
        api_evidence='gh 不可用，无法调用 gh api user'
        api_fix='先安装 gh 并完成用户本人登录；https://cli.github.com/manual/gh_auth_login'
        api_assist='可指导排查'
        return
    fi
    api_output=$(gh api --hostname "${GH_HOST:-github.com}" user --jq '.login' 2>/dev/null)
    api_rc=$?
    if [ "$api_rc" -eq 0 ]; then
        case $api_output in
            ''|null)
                api_status='待确认'
                api_evidence='gh api user 退出码 0，但未安全取得账号名（原始输出未展示）'
                api_fix='检查网络、认证和组织限制后重试；https://www.githubstatus.com/'
                api_assist='可协助排查'
                ;;
            *)
                api_status='通过'
                github_login=$api_output
                api_evidence="gh api user 成功；当前账号 $api_output"
                api_fix='无需处理'
                api_assist='无需协助'
                ;;
        esac
    elif [ "$auth_status" != '通过' ]; then
        api_status='缺失'
        api_evidence="gh api user 退出码 ${api_rc}；登录检查未通过（原始输出未展示）"
        api_fix='先由用户本人完成 gh auth login；https://cli.github.com/manual/gh_auth_login'
        api_assist='可指导；登录必须由用户本人交互完成'
    else
        api_status='待确认'
        api_evidence="gh api user 退出码 ${api_rc}（原始输出未展示）"
        api_fix='检查网络/代理、GitHub 状态和认证范围后重试；https://www.githubstatus.com/'
        api_assist='可协助排查'
    fi
}

check_expected_account() {
    if [ "$EXPECT_ACCOUNT_SET" -ne 1 ]; then
        ACCOUNT_GUARD_OK=1
        return
    fi
    if [ "$api_status" != '通过' ] || [ -z "$github_login" ]; then
        ACCOUNT_GUARD_OK=0
        api_status='待确认'
        api_evidence="无法安全取得当前账号，无法核对 --expect-account ${EXPECT_ACCOUNT}；未读取仓库列表"
        api_fix='请先修复 gh api user、认证或网络后重试；账号核对通过前不会读取仓库列表。'
        api_assist='可协助排查；登录由用户本人完成'
        return
    fi
    expected_lower=$(printf '%s' "$EXPECT_ACCOUNT" | tr '[:upper:]' '[:lower:]')
    actual_lower=$(printf '%s' "$github_login" | tr '[:upper:]' '[:lower:]')
    if [ "$expected_lower" != "$actual_lower" ]; then
        ACCOUNT_GUARD_OK=0
        api_status='待确认'
        api_evidence="当前账号 ${github_login} 与预期 ${EXPECT_ACCOUNT} 不一致；未读取仓库列表"
        api_fix='请使用预期账号重新完成登录，或去掉 --expect-account 后重新检查；不得绕过账号绑定。'
        api_assist='可指导核对账号；登录由用户本人完成'
    else
        ACCOUNT_GUARD_OK=1
        api_evidence="${api_evidence}；账号核对一致（不区分大小写）"
    fi
}

check_repos() {
    if [ "${ACCOUNT_GUARD_OK:-1}" -ne 1 ]; then
        repos_status='缺失'
        repos_evidence='账号核对未通过，未读取仓库列表'
        repos_fix='先修正账号绑定或重新完成 gh api user 检查，再运行 check/sync。'
        repos_assist='可指导核对账号；登录由用户本人完成'
        return
    fi
    if [ "$gh_status" != '通过' ]; then
        repos_status='缺失'
        repos_evidence='gh 不可用，无法只读检查 user/repos'
        repos_fix='先安装 gh 并完成用户本人登录；https://cli.github.com/manual/gh_auth_login'
        repos_assist='可指导排查'
        return
    fi
    repos_output=$(gh api --hostname "${GH_HOST:-github.com}" --method GET 'user/repos?affiliation=owner&per_page=1' --jq 'length' 2>/dev/null)
    repos_rc=$?
    if [ "$repos_rc" -eq 0 ]; then
        case $repos_output in
            ''|*[!0-9]*)
                repos_status='待确认'
                repos_evidence='只读 GET user/repos 退出码 0，但返回格式异常（原始输出未展示）'
                repos_fix='检查 gh 版本、仓库读取权限和组织限制后重试；https://cli.github.com/manual/gh_auth_login'
                repos_assist='可指导排查'
                ;;
            *)
                repos_status='通过'
                repos_evidence="只读 GET user/repos 成功；本页 $repos_output 条"
                repos_fix='无需处理'
                repos_assist='无需协助'
                ;;
        esac
    elif [ "$auth_status" != '通过' ]; then
        repos_status='缺失'
        repos_evidence="只读 GET user/repos 退出码 ${repos_rc}；登录检查未通过（原始输出未展示）"
        repos_fix='先由用户本人完成 gh auth login；https://cli.github.com/manual/gh_auth_login'
        repos_assist='可指导；登录必须由用户本人交互完成'
    else
        repos_status='待确认'
        repos_evidence="只读 GET user/repos 退出码 ${repos_rc}（原始输出未展示）"
        repos_fix='检查 repo 读取权限、组织限制和令牌范围；不要向 agent 提供 token；https://cli.github.com/manual/gh_auth_login'
        repos_assist='可指导检查权限；不索取令牌'
    fi
}

check_python_script() {
    if [ -f "$PY_SCRIPT" ] && [ -r "$PY_SCRIPT" ]; then
        script_status='通过'
        script_evidence="$PY_SCRIPT 可读"
        script_fix='无需处理'
        script_assist='无需协助'
    else
        script_status='缺失'
        script_evidence="缺失或不可读：$PY_SCRIPT"
        script_fix='确认 scripts/ 中的 Shell 和 Python 文件都在，并检查软链接目标。'
        script_assist='可指导修复安装'
    fi
}

run_preflight() {
    detect_package_manager
    check_os_shell
    check_python
    check_gh
    check_auth
    check_api_user
    check_expected_account
    check_repos
    check_python_script
    not_pass=0
    for item_status in \
        "$os_status" "$python_status" "$gh_status" "$auth_status" \
        "$api_status" "$repos_status" "$script_status"
    do
        if [ "$item_status" != '通过' ]; then
            not_pass=$((not_pass + 1))
        fi
    done
}

print_item() {
    printf '\n[%s] %s\n' "$1" "$2"
    printf '  证据：%s\n' "$3"
    printf '  处理：%s\n' "$4"
    printf '  协助：%s\n' "$5"
}

print_checklist() {
    printf '%s\n' '前置条件清单（只读；未安装软件、未修改登录、未修改仓库）'
    print_item "$os_status" '操作系统与 shell' "$os_evidence" "$os_fix" "$os_assist"
    print_item "$python_status" 'Python 3' "$python_evidence" "$python_fix" "$python_assist"
    print_item "$gh_status" 'GitHub CLI' "$gh_evidence" "$gh_fix" "$gh_assist"
    print_item "$auth_status" 'GitHub 登录' "$auth_evidence" "$auth_fix" "$auth_assist"
    print_item "$api_status" 'API 与网络' "$api_evidence" "$api_fix" "$api_assist"
    print_item "$repos_status" '仓库读取能力' "$repos_evidence" "$repos_fix" "$repos_assist"
    print_item "$script_status" 'Python 主脚本' "$script_evidence" "$script_fix" "$script_assist"
}

if [ "$mode" = 'setup' ]; then
    run_preflight
    print_checklist
    if [ "$not_pass" -eq 0 ]; then
        printf '\n当前 GitHub 账号：%s\n' "$github_login"
        printf '%s\n' '准备完成，可以执行 check/sync；本次不会自动继续同步。'
    else
        printf '\n%s\n' '尚未就绪：请按清单逐项处理。sync 在条件不足时不会执行。'
    fi
    if [ "$assist" -eq 1 ]; then
        printf '%s\n' '协助模式：本脚本没有执行安装或登录。主 agent 须对每个安装、配置或登录动作单独征得用户同意，完成后重新运行完整 setup。'
    else
        printf '%s\n' '本次为只读检查；未安装软件、未修改登录、未修改任何仓库。'
    fi
    if [ "$not_pass" -eq 0 ]; then
        exit 0
    fi
    exit 2
fi

run_preflight
if [ "$not_pass" -ne 0 ]; then
    printf '\n%s 前置条件未满足；未调用 Python 主脚本。\n' "$mode" >&2
    print_checklist >&2
    exit 2
fi

exec python3 "$PY_SCRIPT" "$mode" "$@"

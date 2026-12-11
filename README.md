# GitHub Fork Sync

如果你在 GitHub 上 fork 了几个项目，这个 Skill 可以帮你找出哪些 fork 落后于原仓库。你可以先看差了哪些提交，再选几个要更新的仓库，或者这次只查看结果。

同步只更新你自己 fork 的默认分支。同步会保留你在 fork 上做的提交，遇到合并冲突会停下来并报告。

## 安装

脚本需要 `sh`、Python 3.9 或更高版本，以及 GitHub CLI（`gh`）。在 Windows 上可以通过 Git Bash 或 WSL 运行。如果还没登录 GitHub CLI，在终端运行 `gh auth login`。

下载或克隆本项目。在项目目录按你使用的工具选一条命令运行，然后在该工具中手动调用 Skill。

| 工具 | 安装命令 | 调用方式 |
| --- | --- | --- |
| Codex | `sh scripts/install_skill.sh codex` | 输入 `$github-fork-sync`，或从 Skills 列表选择 |
| Claude Code | `sh scripts/install_skill.sh claude` | 输入 `/github-fork-sync` |
| OpenCode | `sh scripts/install_skill.sh opencode` | 支持 Skill 标签的版本可用 `@github-fork-sync`。也可明确要求通过 `skill` 工具加载 `github-fork-sync` |
| Kimi Code | `sh scripts/install_skill.sh kimi` | 输入 `/skill:github-fork-sync`，或从 Skills 列表选择 |

如果已经安装过，或你的工具使用自定义目录，可以把原来的 Skills 目录作为第二个参数。比如原来用共享目录安装的 Kimi Code 用户，可以运行 `sh scripts/install_skill.sh kimi "$HOME/.agents/skills"` 更新原安装。

使用其他支持 Agent Skills 的工具时，把 `SKILL.md`、`LICENSE` 和 `scripts/` 中的两个 `github_fork_sync` 脚本放进该工具的 `github-fork-sync/` Skill 目录，保留 `scripts/` 这一层，然后用工具自己的方式手动调用。

## 第一次使用

1. Skill 会先检查运行环境和 GitHub 登录状态，然后列出各个 fork 是否落后、领先或已与直接上游一致。有可用的比较链接时，可以点开查看待引入的提交和文件差异。
2. 如果有 fork 显示「上游待确认」，先核对清单里的直接上游，再在对话中确认对应的仓库。确认后，Skill 会把上游记在本机。重新调用 Skill 就可以继续。如果某个 fork 的直接上游变了，需要重新确认。
3. 有可以更新的仓库时，助手会问你要更新哪些。你可以更新全部符合条件的仓库、选几个仓库，或只查看结果。即使一开始用了 `sync`，助手也会在展示清单后等你明确确认。更新后会复查结果，并列出需要人工处理的仓库。

如果工具支持给 Skill 传参数，可以用 `check` 只看 fork 状态，用 `setup` 只检查运行环境。这两项都不会修改 GitHub 上的仓库。

## 在终端里检查

也可以直接在终端使用。下载或克隆项目后，在项目目录运行下面两条命令，分别检查运行环境和查看当前账号的 fork。

```sh
sh scripts/github_fork_sync.sh setup
sh scripts/github_fork_sync.sh check
```

想只检查一个仓库，可以追加 `--repo owner/name`。想拿到 JSON，可以加 `--json`。脚本的完整参数和执行规则见 [SKILL.md](SKILL.md)。

如果直接从终端同步，先用 `check` 核对账号和仓库。确认后再运行 `sh scripts/github_fork_sync.sh sync --confirm --expect-account LOGIN --repo owner/name`，把示例中的账号和仓库换成你刚刚确认的值。多个仓库分别传入 `--repo`。

## 许可证

本项目采用 [MIT License](LICENSE)。

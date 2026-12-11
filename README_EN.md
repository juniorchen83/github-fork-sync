# GitHub Fork Sync

[简体中文](README.md) / **English**

If you've forked projects on GitHub, this Skill helps you find out which forks are behind their upstream repositories. Review the incoming commits, then choose which forks to update or stop after reviewing the results.

Syncing updates only the default branches of your own forks. It preserves the commits you've made on your forks and stops to report any merge conflicts.

## Installation

### Option 1: Ask your agent to install it

Copy this prompt into a chat with your agent.

```text
Please install the GitHub Fork Sync Skill for me.
The repository is https://github.com/juniorchen83/github-fork-sync

Download the main branch to a temporary directory and find this client's
Skills directory. Use sh to run scripts/install_skill.sh from the repository,
passing the client name (codex, claude, opencode, or kimi) and the actual Skills directory.

For another compatible client, rename the extracted folder to github-fork-sync
and move the entire folder into the client's Skills directory. If the Skill is
already installed, update it in its existing location.

Tell me where you installed it and how to invoke it manually.
Please stop after installing it and let me invoke the Skill myself.
```

### Option 2: Download and extract the ZIP

1. [Download the ZIP for the main branch](https://github.com/juniorchen83/github-fork-sync/archive/refs/heads/main.zip).
2. Extract it into the Skills directory listed below and rename the resulting `github-fork-sync-main` folder to `github-fork-sync`. Check that `SKILL.md` and `scripts/` are directly inside that folder.
3. Go back to your client and invoke the Skill as shown below.

| Client | Default Skills directory | Manual invocation |
| --- | --- | --- |
| Codex | `~/.agents/skills/` | Enter `$github-fork-sync` or select it from the Skills list |
| Claude Code | `~/.claude/skills/` | Enter `/github-fork-sync` |
| OpenCode | `~/.config/opencode/skills/` | Enter `@github-fork-sync` in versions that support Skill tags, or ask the agent to load the Skill using the `skill` tool |
| Kimi Code | `~/.kimi-code/skills/` | Enter `/skill:github-fork-sync` or select it from the Skills list |

If you've configured a custom Skills directory or use another compatible client, extract the ZIP into the directory your client uses. Option 1 also disables automatic invocation on clients that support that setting.

## First use

The scripts require `sh`, Python 3.9 or later, and the GitHub CLI (`gh`). On Windows, use Git Bash or WSL. If you haven't signed in to the GitHub CLI, run `gh auth login` in your terminal.

1. The Skill checks your environment and GitHub login, then shows whether each fork is behind, ahead of, or up to date with its direct upstream. When a comparison link is available, use it to review the incoming commits and file changes.
2. If a fork's upstream needs confirmation, check the direct upstream shown in the results and confirm it in the chat. The Skill saves that confirmation locally. Invoke the Skill again to continue. If the direct upstream changes, confirm it again.
3. If there are forks you can update, the agent asks which ones to update. You can update all eligible forks, choose specific ones, or stop after reviewing the results. Even if you start with `sync`, the agent shows you the list and waits for your explicit confirmation before updating anything. After an update, the Skill checks the results and lists any repositories that need manual attention.

If your client supports passing arguments to Skills, use `check` to view fork status or `setup` to check the environment. Both commands are read-only on GitHub.

## Check from the terminal

You can also use the scripts directly. After downloading or cloning the repository, run these commands from the project directory to check the environment and view the forks for the signed-in account.

```sh
sh scripts/github_fork_sync.sh setup
sh scripts/github_fork_sync.sh check
```

Add `--repo owner/name` to check a single repository or `--json` for JSON output. See [SKILL.md](SKILL.md) for all arguments and execution rules.

To sync from the terminal, run `check` first and verify the account and repositories. Once you've confirmed the scope, run `sh scripts/github_fork_sync.sh sync --confirm --expect-account LOGIN --repo owner/name` with the account and repository you verified. Repeat `--repo` for each repository you want to sync.

## License

This project is licensed under the [MIT License](LICENSE).

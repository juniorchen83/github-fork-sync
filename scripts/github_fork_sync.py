#!/usr/bin/env python3

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote, unquote


GH_TIMEOUT_SECONDS = 60
COMPARE_SHA_REF = re.compile(r"((?:[a-zA-Z0-9_.-]+:){0,2})([a-fA-F0-9]{7,40})")
ATTENTION_OUTCOMES = {
    "behind",
    "skipped",
    "conflict",
    "failed",
    "behind_after_sync",
    "source_mismatch",
    "unverified",
}
AMBIGUOUS_ERROR_KINDS = {"network", "server_error", "unknown"}
ERROR_LABELS = {
    "authentication": "认证失败",
    "rate_limit": "API 限流",
    "permission_denied": "权限不足",
    "not_found": "当前账号无法读取请求的资源，原因未确认",
    "validation": "参数或分支保护限制",
    "conflict": "合并冲突",
    "ref_conflict": "分支引用冲突",
    "network": "网络错误",
    "server_error": "服务端错误",
    "invalid_response": "响应格式异常",
    "environment": "环境错误",
    "unknown": "未知错误",
}


class GhError(Exception):
    def __init__(self, kind: str, http_status: Optional[int] = None):
        super().__init__(kind)
        self.kind = kind
        self.http_status = http_status


@dataclass
class RepoInfo:
    fork: str
    fork_url: Optional[str]
    upstream: Optional[str]
    upstream_url: Optional[str]
    fork_owner: Optional[str]
    branch: Optional[str]
    upstream_owner: Optional[str]
    upstream_branch: Optional[str]
    fork_id: Optional[int] = None
    upstream_id: Optional[int] = None
    upstream_visibility: Optional[str] = None
    skip_reason: Optional[str] = None
    push_permission: Optional[bool] = None
    update_eligible: bool = False
    update_block_reason: Optional[str] = None


@dataclass
class CompareState:
    status: str
    ahead_by: int
    behind_by: int
    compare_url: Optional[str]


@dataclass(frozen=True)
class BindingRequest:
    fork: str
    fork_id: int
    upstream_id: int


@dataclass(frozen=True)
class UpstreamBinding:
    fork: str
    fork_id: int
    upstream: str
    upstream_id: int
    upstream_visibility: Optional[str]


@dataclass(frozen=True)
class RepoEntry:
    name: Optional[str]
    fork_id: Optional[int] = None
    attention: Optional[str] = None


class UpstreamBindings:
    def __init__(self, hostname: str, account_id: int):
        state_home = Path(os.environ.get("XDG_STATE_HOME") or "~/.local/state").expanduser()
        if not state_home.is_absolute():
            state_home = Path.home() / ".local" / "state"
        self.directory = state_home / "github-fork-sync" / hostname / str(account_id)

    def load(self, fork_id: int) -> Optional[UpstreamBinding]:
        path = self.directory / (str(fork_id) + ".json")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if (
            not isinstance(data, dict)
            or positive_id(data.get("fork_id")) != fork_id
            or positive_id(data.get("upstream_id")) is None
            or not split_full_name(data.get("fork"))
            or not split_full_name(data.get("upstream"))
        ):
            raise ValueError("invalid upstream binding")
        return UpstreamBinding(
            data["fork"], fork_id, data["upstream"], data["upstream_id"],
            repository_visibility(data),
        )

    def known(self) -> Dict[int, UpstreamBinding]:
        records = {}
        for path in self.directory.glob("*.json"):
            if not re.fullmatch(r"[1-9][0-9]{0,19}", path.stem):
                continue
            try:
                record = self.load(int(path.stem))
            except (OSError, ValueError):
                continue
            if record:
                records[record.fork_id] = record
        return records

    def save(self, binding: UpstreamBinding) -> None:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.directory / (str(binding.fork_id) + ".json")
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.directory, delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump({
                    "fork": binding.fork,
                    "fork_id": binding.fork_id,
                    "upstream": binding.upstream,
                    "upstream_id": binding.upstream_id,
                    "visibility": binding.upstream_visibility,
                }, temporary, ensure_ascii=False)
                temporary.write("\n")
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


class GitHubCLI:
    def __init__(self, executable: str, hostname: str):
        self.executable = executable
        self.hostname = hostname

    def api(self, arguments: Sequence[str], input_text: Optional[str] = None) -> str:
        command = [self.executable, "api", "--hostname", self.hostname] + list(arguments)
        try:
            completed = subprocess.run(
                command,
                input=input_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=GH_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise GhError("network")
        except OSError:
            raise GhError("environment")

        if completed.returncode != 0:
            raise GhError(
                classify_gh_error(completed.stdout, completed.stderr),
                extract_http_status(completed.stdout, completed.stderr),
            )
        return completed.stdout

    def get_json(self, arguments: Sequence[str]) -> Dict[str, Any]:
        return json_object(self.api(arguments))


def json_object(raw: str) -> Dict[str, Any]:
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        raise GhError("invalid_response")
    if not isinstance(value, dict):
        raise GhError("invalid_response")
    return value


class RepoRequests:
    def __init__(self, cli: GitHubCLI, result: Dict[str, Any], attempt: int = 1):
        self.cli = cli
        self.diagnostics = result["diagnostics"]
        self.attempt = attempt

    def request(
        self, stage: str, endpoint: str, method: str = "GET",
        payload: Optional[Dict[str, Any]] = None,
    ) -> str:
        entry = {
            "stage": stage, "attempt": self.attempt, "http_status": None, "error_kind": None,
        }
        self.diagnostics.append(entry)
        arguments = ["--include", "--method", method, endpoint]
        if payload is not None:
            arguments.extend(["--input", "-"])
        try:
            raw = self.cli.api(arguments, json.dumps(payload) if payload is not None else None)
        except GhError as exc:
            if method == "PATCH" and exc.kind == "conflict":
                exc = GhError("ref_conflict", exc.http_status)
            entry["http_status"] = exc.http_status
            entry["error_kind"] = exc.kind
            raise exc
        header, _, body = raw.partition("\n\n")
        match = re.match(r"HTTP/\S+\s+(\d{3})\b", header)
        if not match:
            raise self.invalid_response()
        status = int(match.group(1))
        entry["http_status"] = status
        expected = {"GET": (200,), "PATCH": (200,), "POST": (201, 204)}
        if status not in expected[method]:
            raise self.invalid_response()
        return body

    def get_json(self, stage: str, endpoint: str) -> Dict[str, Any]:
        body = self.request(stage, endpoint)
        try:
            return json_object(body)
        except GhError:
            raise self.invalid_response()

    def invalid_response(self) -> GhError:
        entry = self.diagnostics[-1]
        entry["error_kind"] = "invalid_response"
        return GhError("invalid_response", entry["http_status"])


def classify_gh_error(stdout: str, stderr: str) -> str:
    status = extract_http_status(stdout, stderr)
    text = (stdout + "\n" + stderr).lower()

    if status == 401:
        return "authentication"
    if status in (403, 429):
        if any(
            marker in text
            for marker in (
                "rate limit",
                "rate-limit",
                "secondary rate",
                "abuse detection",
                "retry after",
                "retry-after:",
            )
        ) or re.search(r"(?m)^x-ratelimit-remaining:[ \t]*0\s*$", text):
            return "rate_limit"
        return "permission_denied" if status == 403 else "rate_limit"
    if status == 404:
        return "not_found"
    if status == 409:
        return "conflict"
    if status in (400, 422):
        return "validation"
    if status == 408:
        return "network"
    if status is not None and 500 <= status <= 599:
        return "server_error"
    if status is not None and 400 <= status <= 499:
        return "unknown"

    if any(
        marker in text
        for marker in (
            "not logged in",
            "authentication",
            "unauthorized",
            "gh auth login",
        )
    ):
        return "authentication"
    if "rate limit" in text or "secondary rate" in text:
        return "rate_limit"
    if any(
        marker in text
        for marker in (
            "could not resolve host",
            "connection reset",
            "connection refused",
            "connection timed out",
            "connection failed",
            "failed to connect",
            "network is unreachable",
            "network error",
            "temporary failure in name resolution",
            "timeout",
            "timed out",
        )
    ):
        return "network"
    return "unknown"


def extract_http_status(stdout: str, stderr: str) -> Optional[int]:
    header = re.match(r"HTTP/\S+\s+(\d{3})\b", stdout)
    if header:
        return int(header.group(1))
    for raw in (stdout, stderr):
        try:
            value = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            value = None
        if isinstance(value, dict):
            status = value.get("status")
            if isinstance(status, int) and not isinstance(status, bool):
                return status

    match = re.search(r"\bHTTP\s+(\d{3})\b", stdout + "\n" + stderr, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def parse_json_stream(raw: str) -> List[Any]:
    decoder = json.JSONDecoder()
    values: List[Any] = []
    position = 0
    length = len(raw)

    while position < length:
        while position < length and raw[position].isspace():
            position += 1
        if position >= length:
            break
        try:
            value, position = decoder.raw_decode(raw, position)
        except json.JSONDecodeError:
            raise GhError("invalid_response")
        values.append(value)
    return values


def parse_paginated_repositories(raw: str) -> List[Any]:
    repositories: List[Any] = []
    for value in parse_json_stream(raw):
        if isinstance(value, list):
            repositories.extend(value)
        elif isinstance(value, dict) and isinstance(value.get("items"), list):
            repositories.extend(value["items"])
        else:
            raise GhError("invalid_response")
    return repositories


def split_full_name(value: Any) -> Optional[Tuple[str, str]]:
    if not isinstance(value, str):
        return None
    parts = value.split("/")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    if any(character.isspace() for character in value):
        return None
    return parts[0], parts[1]


def positive_id(value: Any) -> Optional[int]:
    return value if type(value) is int and value > 0 else None


def repository_visibility(data: Dict[str, Any]) -> Optional[str]:
    visibility = data.get("visibility")
    if visibility in ("public", "private", "internal"):
        return visibility
    private = data.get("private")
    if isinstance(private, bool):
        return "private" if private else "public"
    return None


def github_url(full_name: Optional[str]) -> Optional[str]:
    if split_full_name(full_name) is None:
        return None
    return "https://github.com/" + full_name


def repo_path(full_name: str) -> str:
    parts = split_full_name(full_name)
    if parts is None:
        raise GhError("invalid_response")
    return "/".join(quote(part, safe="") for part in parts)


def compare_refs(info: RepoInfo, source_sha: Optional[str]) -> Tuple[str, str]:
    base = source_sha or quote(info.upstream_owner, safe="") + ":" + quote(
        info.upstream_branch, safe=""
    )
    head = quote(info.fork_owner, safe="") + ":" + quote(info.branch, safe="")
    return base, head


def incoming_compare_range(
    base: str, head: str, permalink: Any, source_sha: Optional[str],
) -> Optional[str]:
    # The API comparison counts commits in the fork. Flip its immutable refs to show incoming changes.
    if isinstance(permalink, str) and "/compare/" in permalink:
        comparison = unquote(permalink.rsplit("/compare/", 1)[1])
        upstream_commit, _, fork_commit = comparison.partition("...")
        upstream_ref = COMPARE_SHA_REF.fullmatch(upstream_commit)
        if upstream_ref and COMPARE_SHA_REF.fullmatch(fork_commit):
            if source_sha is None:
                return fork_commit + "..." + upstream_commit
            qualifier, abbreviation = upstream_ref.groups()
            if source_sha.startswith(abbreviation.lower()):
                return fork_commit + "..." + qualifier + source_sha

    # A moving branch link still works for a read-only preview. After writing, it might be empty.
    if source_sha is None:
        return head + "..." + base
    return None


def load_repo_info(
    requests: RepoRequests,
    requested_name: str,
    account: str,
    stage: str = "fork",
) -> RepoInfo:
    detail = requests.get_json(stage, "repos/" + repo_path(requested_name))
    requested_parts = split_full_name(requested_name)
    if requested_parts is None:
        raise GhError("invalid_response")

    full_name_value = detail.get("full_name")
    full_name = full_name_value if split_full_name(full_name_value) else requested_name
    full_name_parts = split_full_name(full_name)
    if full_name_parts is None:
        raise GhError("invalid_response")

    owner_value = detail.get("owner")
    owner_login = owner_value.get("login") if isinstance(owner_value, dict) else None
    if not isinstance(owner_login, str) or not owner_login:
        owner_login = full_name_parts[0]

    parent = detail.get("parent") if isinstance(detail.get("parent"), dict) else None
    parent_full_name_value = parent.get("full_name") if parent else None
    parent_full_name = (
        parent_full_name_value if split_full_name(parent_full_name_value) else None
    )
    parent_parts = split_full_name(parent_full_name)
    parent_owner_value = parent.get("owner") if parent else None
    parent_owner_login = (
        parent_owner_value.get("login") if isinstance(parent_owner_value, dict) else None
    )
    if not isinstance(parent_owner_login, str) or not parent_owner_login:
        parent_owner_login = parent_parts[0] if parent_parts else None

    fork_url_value = detail.get("html_url")
    fork_url = fork_url_value if isinstance(fork_url_value, str) else github_url(full_name)
    upstream_url_value = parent.get("html_url") if parent else None
    upstream_url = (
        upstream_url_value
        if isinstance(upstream_url_value, str)
        else github_url(parent_full_name)
    )
    branch_value = detail.get("default_branch")
    branch = branch_value if isinstance(branch_value, str) and branch_value else None
    upstream_branch_value = parent.get("default_branch") if parent else None
    upstream_branch = (
        upstream_branch_value
        if isinstance(upstream_branch_value, str) and upstream_branch_value
        else None
    )
    permissions = detail.get("permissions")
    push_value = permissions.get("push") if isinstance(permissions, dict) else None
    push_permission = push_value if isinstance(push_value, bool) else None

    info = RepoInfo(
        fork=full_name,
        fork_url=fork_url,
        upstream=parent_full_name,
        upstream_url=upstream_url,
        fork_owner=owner_login,
        branch=branch,
        upstream_owner=parent_owner_login,
        upstream_branch=upstream_branch,
        fork_id=positive_id(detail.get("id")),
        upstream_id=positive_id(parent.get("id")) if parent else None,
        upstream_visibility=repository_visibility(parent) if parent else None,
        push_permission=push_permission,
    )

    if detail.get("fork") is not True:
        info.skip_reason = "不是 fork 仓库"
    elif owner_login.lower() != account.lower():
        info.skip_reason = "不属于当前账号的自有 fork"
    elif full_name_parts[0].lower() != owner_login.lower():
        info.skip_reason = "fork 路径和返回的账号所有者不一致"
    elif detail.get("archived") is True:
        info.skip_reason = "仓库已归档"
    elif detail.get("disabled") is True:
        info.skip_reason = "仓库已禁用"
    elif parent is None:
        info.skip_reason = "缺少直接上游"
    elif parent_full_name is None or parent_owner_login is None:
        info.skip_reason = "无法识别直接上游"
    elif branch is None:
        info.skip_reason = "无法识别 fork 默认分支"
    elif upstream_branch is None:
        info.skip_reason = "无法识别上游默认分支"

    if info.skip_reason:
        info.update_block_reason = info.skip_reason
        return info

    block_reasons = []
    if info.push_permission is False:
        block_reasons.append("当前账号无写权限")
    if info.branch != info.upstream_branch:
        block_reasons.append(
            "默认分支不同名（fork: {}，upstream: {}）".format(info.branch, info.upstream_branch)
        )

    if block_reasons:
        info.update_block_reason = "；".join(block_reasons)
    else:
        info.update_eligible = True

    return info


def read_compare(
    requests: RepoRequests, info: RepoInfo, stage: str, source_sha: Optional[str] = None,
) -> CompareState:
    base, head = compare_refs(info, source_sha)
    path = repo_path(info.fork) + "/compare/"
    data = requests.get_json(stage, "repos/" + path + base + "..." + head)
    ahead_by = data.get("ahead_by")
    behind_by = data.get("behind_by")
    if (
        not isinstance(ahead_by, int)
        or isinstance(ahead_by, bool)
        or ahead_by < 0
        or not isinstance(behind_by, int)
        or isinstance(behind_by, bool)
        or behind_by < 0
    ):
        raise requests.invalid_response()

    if behind_by == 0 and ahead_by == 0:
        status = "identical"
    elif behind_by == 0:
        status = "ahead"
    elif ahead_by == 0:
        status = "behind"
    else:
        status = "diverged"

    compare_url = None
    if behind_by > 0 and stage == "compare_before":
        preview = incoming_compare_range(base, head, data.get("permalink_url"), source_sha)
        if preview is not None:
            compare_url = "https://" + requests.cli.hostname + "/" + path + preview
    return CompareState(
        status=status, ahead_by=ahead_by, behind_by=behind_by, compare_url=compare_url,
    )


def empty_result(fork: Optional[str] = None) -> Dict[str, Any]:
    return {
        "fork": fork,
        "fork_id": None,
        "fork_url": github_url(fork),
        "upstream": None,
        "upstream_id": None,
        "upstream_url": None,
        "upstream_visibility": None,
        "confirmed_upstream": None,
        "confirmed_upstream_id": None,
        "confirmed_upstream_visibility": None,
        "upstream_binding": "unknown",
        "upstream_notice": None,
        "branch": None,
        "upstream_branch": None,
        "push_permission": None,
        "update_eligible": False,
        "update_block_reason": None,
        "source_sha": None,
        "compare_url": None,
        "base_branch": None,  # Retained for JSON consumers of the former merge-upstream response.
        "before_status": "unknown",
        "before_ahead_by": None,
        "before_behind_by": None,
        "after_status": "unknown",
        "after_ahead_by": None,
        "after_behind_by": None,
        "action": "none",
        "outcome": "failed",
        "merge_type": None,
        "message": "",
        "error_kind": None,
        "http_status": None,
        "diagnostics": [],
        "verified": False,
    }


def apply_repo_info(result: Dict[str, Any], info: RepoInfo) -> None:
    result.update(
        fork=info.fork, fork_id=info.fork_id, fork_url=info.fork_url,
        upstream=info.upstream, upstream_id=info.upstream_id, upstream_url=info.upstream_url,
        upstream_visibility=info.upstream_visibility, branch=info.branch,
        upstream_branch=info.upstream_branch, push_permission=info.push_permission,
        update_eligible=info.update_eligible, update_block_reason=info.update_block_reason,
    )


def upstream_change_message(
    old_name: str, old_id: int, info: RepoInfo,
) -> str:
    return (
        "直接上游已从 {}（仓库 ID {}）变为 {}（仓库 ID {}），等待确认新上游"
        .format(old_name, old_id, info.upstream, info.upstream_id)
    )


def apply_visibility_notice(result: Dict[str, Any], visibility: Optional[str]) -> None:
    if visibility is None:
        return
    result["upstream_visibility"] = visibility
    if result["confirmed_upstream_visibility"] == "public" and visibility == "private":
        notice = "已核实直接上游由公开转为私有"
        previous_notice = result["upstream_notice"]
        if not previous_notice:
            result["upstream_notice"] = notice
        elif notice not in previous_notice:
            result["upstream_notice"] = previous_notice + "。" + notice


def apply_upstream_binding(
    result: Dict[str, Any], info: RepoInfo, bindings: UpstreamBindings,
) -> None:
    try:
        binding = bindings.load(info.fork_id) if info.fork_id is not None else None
    except (OSError, ValueError):
        result["upstream_binding"] = "unknown"
        result["update_eligible"] = False
        result["update_block_reason"] = "无法读取本机确认的上游记录，需重新核对"
        return

    result["confirmed_upstream"] = binding.upstream if binding else None
    result["confirmed_upstream_id"] = binding.upstream_id if binding else None
    result["confirmed_upstream_visibility"] = binding.upstream_visibility if binding else None
    result["upstream_notice"] = None
    if info.fork_id is None or info.upstream_id is None or info.upstream is None:
        result["upstream_binding"] = "unknown"
        result["update_eligible"] = False
        if not result["update_block_reason"]:
            result["update_block_reason"] = "无法核验 fork 或直接上游的仓库 ID"
        return
    if binding is None:
        result["upstream_binding"] = "unconfirmed"
        result["update_eligible"] = False
        result["update_block_reason"] = info.update_block_reason or "首次识别直接上游，等待确认"
        return
    if binding.upstream_id != info.upstream_id:
        result["upstream_binding"] = "changed"
        result["update_eligible"] = False
        result["update_block_reason"] = upstream_change_message(
            binding.upstream, binding.upstream_id, info
        )
        return

    result["upstream_binding"] = "confirmed"
    if info.upstream.lower() != binding.upstream.lower():
        result["upstream_notice"] = "同一上游仓库的名称已从 {} 变为 {}".format(
            binding.upstream, info.upstream
        )
    apply_visibility_notice(result, info.upstream_visibility)


def apply_compare(result: Dict[str, Any], prefix: str, state: CompareState) -> None:
    result[prefix + "_status"] = state.status
    result[prefix + "_ahead_by"] = state.ahead_by
    result[prefix + "_behind_by"] = state.behind_by


def clear_after_compare(result: Dict[str, Any]) -> None:
    result["after_status"] = "unknown"
    result["after_ahead_by"] = None
    result["after_behind_by"] = None


def error_label(kind: Optional[str]) -> str:
    return ERROR_LABELS.get(kind or "", "未知错误")


def error_detail(error: GhError) -> str:
    label = error_label(error.kind)
    if error.http_status is not None:
        return "HTTP {}，{}".format(error.http_status, label)
    return label


def apply_error(result: Dict[str, Any], error: GhError) -> None:
    result["error_kind"] = error.kind
    result["http_status"] = error.http_status


def upstream_read_failure(
    requests: RepoRequests, info: RepoInfo, result: Dict[str, Any],
    error: GhError, stage_label: str,
) -> str:
    apply_error(result, error)
    reason = stage_label + "失败（" + error_detail(error) + "）"
    if error.kind not in ("not_found", "permission_denied", "validation") or not info.upstream:
        return reason

    endpoint = (
        "repositories/" + str(info.upstream_id) if info.upstream_id
        else "repos/" + repo_path(info.upstream)
    )
    try:
        detail = requests.get_json("upstream_repository", endpoint)
        if info.upstream_id is not None and positive_id(detail.get("id")) != info.upstream_id:
            raise requests.invalid_response()
    except GhError as exc:
        apply_error(result, exc)
        if exc.kind == "not_found":
            return "当前账号无法访问直接上游 {}（HTTP 404），原因未确认".format(info.upstream)
        return "直接上游详情读取失败（{}）".format(error_detail(exc))

    if result["upstream_binding"] == "confirmed":
        apply_visibility_notice(result, repository_visibility(detail))
    return "直接上游仓库可读取，" + reason


def stop_sync(result: Dict[str, Any], reason: str) -> None:
    result["verified"] = False
    result["update_eligible"] = False
    result["update_block_reason"] = reason
    if result["action"] == "sync":
        result["outcome"] = "unverified"
        result["message"] = "已发出的请求仅使用已核验的上游提交。后续同步已停止：" + reason
        clear_after_compare(result)
    else:
        result["outcome"] = "skipped"
        result["message"] = reason + "，已跳过同步"


def recheck_target(
    requests: RepoRequests, info: RepoInfo, result: Dict[str, Any],
    account: str, bindings: UpstreamBindings, stage: str,
) -> Optional[RepoInfo]:
    try:
        latest = load_repo_info(requests, info.fork, account, stage)
    except GhError as exc:
        apply_error(result, exc)
        stop_sync(result, "无法重新核对 fork 及其直接上游（" + error_detail(exc) + "）")
        return None

    if latest.fork_id != info.fork_id:
        stop_sync(result, "同名仓库的 ID 已变化，需重新检查")
        return None
    apply_repo_info(result, latest)
    apply_upstream_binding(result, latest, bindings)
    if (
        latest.upstream_id is not None and latest.upstream_id != info.upstream_id
        and latest.upstream is not None
    ):
        result["upstream_binding"] = "changed"
        stop_sync(result, upstream_change_message(info.upstream, info.upstream_id, latest))
        return None
    if not result["update_eligible"]:
        stop_sync(result, result["update_block_reason"] or "无法重新确认同步来源")
        return None
    if latest.branch != info.branch or latest.upstream_branch != info.upstream_branch:
        stop_sync(result, "fork 或上游默认分支已变化，需重新检查")
        return None
    return latest


def pinned_source_sha(requests: RepoRequests, info: RepoInfo) -> str:
    # The repository ID scopes the branch read to the confirmed source even if a name changes.
    endpoint = "repositories/{}/branches/{}".format(
        info.upstream_id, quote(info.upstream_branch, safe="")
    )
    branch = requests.get_json("upstream_branch", endpoint)
    commit = branch.get("commit")
    sha = commit.get("sha") if isinstance(commit, dict) else None
    if (
        branch.get("name") != info.upstream_branch or not isinstance(sha, str)
        or not re.fullmatch(r"[0-9a-fA-F]{40}", sha) or sha == "0" * 40
    ):
        raise requests.invalid_response()
    return sha.lower()


def unchanged_result(result: Dict[str, Any], state: CompareState) -> None:
    if state.ahead_by == 0:
        result["outcome"] = "unchanged"
        result["message"] = "与上游完全一致"
    else:
        result["outcome"] = "ahead"
        result["message"] = "已包含上游更新，保留个人提交"


def sync_round(
    requests: RepoRequests, info: RepoInfo, result: Dict[str, Any],
    account: str, bindings: UpstreamBindings,
) -> bool:
    try:
        source_sha = pinned_source_sha(requests, info)
    except GhError as exc:
        reason = upstream_read_failure(requests, info, result, exc, "读取上游默认分支提交")
        stop_sync(result, reason)
        return False
    if requests.attempt > 1 and source_sha != result["source_sha"]:
        stop_sync(result, "上游默认分支提交已变化，需重新检查")
        return False
    try:
        before = read_compare(requests, info, "compare_before", source_sha)
    except GhError as exc:
        reason = upstream_read_failure(requests, info, result, exc, "同步前比较")
        stop_sync(result, reason)
        return False
    if requests.attempt == 1:
        apply_compare(result, "before", before)
    apply_compare(result, "after", before)
    if before.behind_by == 0:
        if requests.attempt == 1:
            unchanged_result(result, before)
        else:
            result["outcome"] = "updated"
            result["verified"] = True
            result["message"] = "补做检查时已包含核验的上游提交"
        return False

    latest = recheck_target(requests, info, result, account, bindings, "pre_write_fork")
    if latest is None:
        return False
    if requests.attempt == 1:
        result["compare_url"] = before.compare_url

    fork_endpoint = "repos/" + repo_path(latest.fork)
    fast_forward = before.ahead_by == 0
    if fast_forward:
        method = "PATCH"
        endpoint = fork_endpoint + "/git/refs/heads/" + quote(latest.branch, safe="")
        payload = {"sha": source_sha, "force": False}
    else:
        method = "POST"
        endpoint = fork_endpoint + "/merges"
        payload = {"base": latest.branch, "head": source_sha}

    result["action"] = "sync"
    result["verified"] = False
    result["source_sha"] = source_sha
    result["merge_type"] = None
    result["error_kind"] = None
    ambiguous = False
    try:
        requests.request("write", endpoint, method, payload)
    except GhError as exc:
        apply_error(result, exc)
        ambiguous = exc.kind in AMBIGUOUS_ERROR_KINDS or exc.kind == "invalid_response"
        if not ambiguous:
            if exc.kind in ("conflict", "ref_conflict"):
                result["outcome"] = "conflict"
                result["message"] = (
                    "快进更新遇到分支引用冲突，需要人工处理" if exc.kind == "ref_conflict"
                    else "同步冲突，需要人工处理"
                )
            else:
                result["outcome"] = "failed"
                result["message"] = "指定提交的同步请求失败（{}）".format(error_detail(exc))
            return False
    else:
        result["http_status"] = requests.diagnostics[-1]["http_status"]
        if result["http_status"] != 204:
            result["merge_type"] = "fast_forward" if fast_forward else "merge"

    verified_target = recheck_target(
        requests, latest, result, account, bindings, "verify_fork"
    )
    if verified_target is None:
        return False
    try:
        after = read_compare(requests, verified_target, "compare_after", source_sha)
    except GhError as exc:
        apply_error(result, exc)
        clear_after_compare(result)
        result["outcome"] = "unverified"
        result["message"] = (
            ("同步请求结果不明" if ambiguous else "同步请求已返回成功")
            + "，写后比较失败（" + error_detail(exc) + "）"
        )
        return False

    apply_compare(result, "after", after)
    if after.behind_by == 0:
        result["outcome"] = "updated"
        result["verified"] = True
        if ambiguous:
            result["message"] = "同步请求结果不明，复核确认已包含指定的上游提交"
        elif result["http_status"] == 204:
            unchanged_result(result, after)
            result["message"] = "请求合并时已包含指定的上游提交，复核通过"
        elif result["merge_type"] == "fast_forward":
            result["message"] = "快进同步，复核通过"
        elif result["merge_type"] == "merge":
            result["message"] = "合并同步，复核通过"
        else:
            result["message"] = "复核确认已包含指定的上游提交"
        return False

    result["outcome"] = "behind_after_sync"
    if ambiguous:
        result["message"] = "同步请求结果不明，复核仍落后于指定提交"
        return False
    if requests.attempt == 1:
        result["message"] = "写后复核仍落后于指定提交，将补做一次"
        return True
    result["message"] = "补做后的复核仍落后于指定提交，需人工处理"
    return False


def process_repository(
    cli: GitHubCLI, entry: RepoEntry, account: str, mode: str, bindings: UpstreamBindings,
) -> Tuple[Dict[str, Any], Optional[RepoInfo]]:
    result = empty_result(entry.name)
    if entry.name is None:
        stop_sync(result, entry.attention or "无法识别仓库")
        return result, None
    requests = RepoRequests(cli, result)
    try:
        info = load_repo_info(requests, entry.name, account)
    except GhError as exc:
        apply_error(result, exc)
        reason = "fork 详情读取失败（{}）".format(error_detail(exc))
        if entry.attention:
            reason = entry.attention + "。" + reason
        result["message"] = reason
        return result, None
    if entry.fork_id is not None and entry.fork_id != info.fork_id:
        stop_sync(result, "同名仓库的 ID 已变化，需重新检查")
        return result, None

    apply_repo_info(result, info)
    apply_upstream_binding(result, info, bindings)
    if entry.attention:
        result["update_eligible"] = False
        reason = result["update_block_reason"]
        result["update_block_reason"] = (
            entry.attention + "。" + reason if reason else entry.attention
        )
    if info.skip_reason or result["upstream_binding"] == "changed":
        stop_sync(result, result["update_block_reason"] or info.skip_reason)
        return result, None
    if mode == "sync":
        if not result["update_eligible"]:
            stop_sync(result, result["update_block_reason"] or "无法核验直接上游")
            return result, None
        retry = sync_round(requests, info, result, account, bindings)
        return result, info if retry else None

    result["action"] = "check"
    try:
        before = read_compare(requests, info, "compare_before")
    except GhError as exc:
        reason = upstream_read_failure(requests, info, result, exc, "分支比较")
        result["message"] = entry.attention + "。" + reason if entry.attention else reason
        result["update_eligible"] = False
        result["update_block_reason"] = reason
        return result, None

    apply_compare(result, "before", before)
    apply_compare(result, "after", before)
    result["compare_url"] = before.compare_url
    if before.behind_by == 0:
        unchanged_result(result, before)
    else:
        result["outcome"] = "behind"
        result["message"] = "落后上游"
        if result["update_eligible"]:
            result["message"] += "，待同步"
    if result["update_block_reason"]:
        result["message"] += "。" + result["update_block_reason"]
    return result, None


def confirm_upstream(
    cli: GitHubCLI, confirmation: BindingRequest, account: str, bindings: UpstreamBindings,
) -> Dict[str, Any]:
    result = empty_result(confirmation.fork)
    requests = RepoRequests(cli, result)
    try:
        info = load_repo_info(requests, confirmation.fork, account)
    except GhError as exc:
        apply_error(result, exc)
        result["message"] = "无法核对待确认的 fork（{}）".format(error_detail(exc))
        return result
    apply_repo_info(result, info)
    if (
        info.skip_reason or info.fork_id != confirmation.fork_id
        or info.upstream_id != confirmation.upstream_id
    ):
        stop_sync(result, "待确认的 fork 或直接上游已与清单不一致，请重新检查")
        return result
    binding = UpstreamBinding(
        info.fork, info.fork_id, info.upstream, info.upstream_id, info.upstream_visibility
    )
    try:
        bindings.save(binding)
    except OSError:
        result["message"] = "保存本机上游确认记录失败"
        return result
    result["action"] = "confirm"
    result["outcome"] = "confirmed"
    result["message"] = "已保存本机上游确认记录，请重新运行 check"
    result["upstream_binding"] = "confirmed"
    result["confirmed_upstream"] = binding.upstream
    result["confirmed_upstream_id"] = binding.upstream_id
    result["confirmed_upstream_visibility"] = binding.upstream_visibility
    return result


def repository_entries(
    cli: GitHubCLI, requested: Optional[List[str]], known: Dict[int, UpstreamBinding],
) -> List[RepoEntry]:
    if requested is not None:
        return [RepoEntry(name) for name in requested]

    raw = cli.api(["--paginate", "user/repos?affiliation=owner&per_page=100"])
    repositories = parse_paginated_repositories(raw)
    entries = []
    seen = set()
    missing = dict(known)
    for repository in repositories:
        if not isinstance(repository, dict):
            continue
        repo_id = positive_id(repository.get("id"))
        if repository.get("fork") is not True and repo_id not in known:
            continue
        missing.pop(repo_id, None)
        name = repository.get("full_name")
        if split_full_name(name) is None:
            entries.append(RepoEntry(None, attention="仓库列表缺少有效名称"))
            continue
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        entries.append(RepoEntry(name, repo_id))

    for previous in missing.values():
        entries.append(RepoEntry(previous.fork, previous.fork_id, "本次全量列表未找到此前确认的 fork"))
    entries.sort(key=lambda entry: (entry.name or "").lower())
    return entries


def unique_requested_repositories(values: Optional[List[str]]) -> Optional[List[str]]:
    if values is None:
        return None
    unique: List[str] = []
    seen = set()
    for value in values:
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    unique.sort(key=str.lower)
    return unique


def build_summary(mode: str, results: List[Dict[str, Any]]) -> Dict[str, int]:
    updated = sum(1 for result in results if result["outcome"] == "updated")
    needs_attention = sum(
        1 for result in results
        if result["outcome"] in ATTENTION_OUTCOMES
        or (mode == "check" and not result["update_eligible"])
    )
    return {
        "total": len(results),
        "updated": updated,
        "fast_forwarded": sum(
            1
            for result in results
            if result["outcome"] == "updated"
            and result["merge_type"] == "fast_forward"
        ),
        "merged": sum(
            1
            for result in results
            if result["outcome"] == "updated" and result["merge_type"] == "merge"
        ),
        "unchanged": sum(
            1 for result in results if result["outcome"] == "unchanged"
        ),
        "ahead": sum(1 for result in results if result["outcome"] == "ahead"),
        "behind": sum(1 for result in results if result["outcome"] == "behind"),
        "source_mismatch": sum(
            1 for result in results if result["outcome"] == "source_mismatch"
        ),
        "upstream_changed": sum(
            1 for result in results if result["upstream_binding"] == "changed"
        ),
        "upstream_unconfirmed": sum(
            1 for result in results
            if result["upstream_binding"] == "unconfirmed" and result["upstream_id"] is not None
        ),
        "confirmed": sum(1 for result in results if result["outcome"] == "confirmed"),
        "needs_attention": needs_attention,
        "failed": sum(1 for result in results if result["outcome"] == "failed"),
    }


def emit_json(mode: str, account: Optional[str], results: List[Dict[str, Any]]) -> None:
    payload = {
        "mode": mode,
        "account": account,
        "results": results,
        "summary": build_summary(mode, results),
    }
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def format_compare(result: Dict[str, Any], prefix: str) -> str:
    status = result[prefix + "_status"]
    ahead_by = result[prefix + "_ahead_by"]
    behind_by = result[prefix + "_behind_by"]
    if status == "unknown" or not isinstance(ahead_by, int) or not isinstance(behind_by, int):
        return "未获取"
    if status == "identical":
        return "完全一致"
    if status == "ahead":
        return "领先 {}，落后 {}".format(ahead_by, behind_by)
    if status == "diverged":
        return "分叉（领先 {}，落后 {}）".format(ahead_by, behind_by)
    return "领先 {}，落后 {}".format(ahead_by, behind_by)


def emit_text(
    mode: str,
    account: Optional[str],
    results: List[Dict[str, Any]],
    summary: Dict[str, int],
) -> None:
    print("模式：" + {"check": "检查", "sync": "同步", "confirm-upstream": "确认直接上游"}[mode])
    print("账号：" + (account or "未知"))
    print(
        "共 {total} 个仓库：已同步 {updated}（快进 {fast_forwarded}，合并 {merged}），"
        "完全一致 {unchanged}，落后上游 {behind}，仅领先 {ahead}，"
        "已记录上游 {confirmed}，上游变更 {upstream_changed}，"
        "待首次确认 {upstream_unconfirmed}，需关注 {needs_attention}，失败 {failed}".format(
            **summary
        )
    )

    if not results:
        print("未找到自有 fork，无需处理。")
        return

    outcome_labels = {
        "updated": "已同步",
        "unchanged": "完全一致",
        "ahead": "仅领先",
        "behind": "落后上游",
        "skipped": "已跳过",
        "conflict": "冲突",
        "failed": "失败",
        "behind_after_sync": "未完全同步",
        "source_mismatch": "写入来源异常",
        "unverified": "未确认",
        "confirmed": "已确认上游",
    }
    action_labels = {
        "none": "未执行同步", "check": "仅检查", "sync": "执行同步", "confirm": "记录确认",
    }
    stage_labels = {
        "fork": "读取 fork",
        "upstream_repository": "读取上游仓库",
        "upstream_branch": "读取上游提交",
        "compare_before": "写前比较",
        "pre_write_fork": "写入前核对上游",
        "write": "同步请求",
        "verify_fork": "写后核对上游",
        "compare_after": "写后比较",
        "retry_fork": "补做前核对上游",
    }

    for result in results:
        print("")
        print("- " + (result["fork"] or "未知仓库"))
        print("  分支：" + (result["branch"] or "未知"))
        upstream = result["upstream"] or "未知"
        print("  上游：" + upstream + "（" + (result["upstream_branch"] or "未知") + "）")
        if result["confirmed_upstream"]:
            print("  此前确认的上游：" + result["confirmed_upstream"])
        if result["upstream_notice"]:
            print("  上游信息：" + result["upstream_notice"])
        if result["push_permission"] is True:
            push_label = "是"
        elif result["push_permission"] is False:
            push_label = "否"
        else:
            push_label = "未知"
        print("  写权限：" + push_label)
        eligibility_label = "是" if result["update_eligible"] else "否"
        if result["update_block_reason"]:
            eligibility_label += "（" + result["update_block_reason"] + "）"
        print("  静态可更新：" + eligibility_label)
        if result["source_sha"]:
            print("  已锁定的上游提交：" + result["source_sha"])
        print("  同步前：" + format_compare(result, "before"))
        if result["compare_url"]:
            print("  查看上游改动 " + result["compare_url"])
        print("  执行：" + action_labels.get(result["action"], result["action"]))
        if result["verified"]:
            after_prefix = "写后复核："
        elif result["action"] == "sync":
            after_prefix = "同步后："
        else:
            after_prefix = "当前状态："
        print("  " + after_prefix + format_compare(result, "after"))
        outcome = outcome_labels.get(result["outcome"], result["outcome"])
        if result["outcome"] == "behind" and result["update_eligible"]:
            outcome += "，待同步"
        if result["merge_type"]:
            outcome += "（" + result["merge_type"] + "）"
        print("  结果：" + outcome)
        print("  说明：" + result["message"])
        for entry in result["diagnostics"]:
            stage = stage_labels[entry["stage"]]
            status = entry["http_status"]
            detail = "HTTP {}".format(status) if status is not None else "未取得 HTTP 状态"
            if entry["error_kind"]:
                detail += "，" + error_label(entry["error_kind"])
            print("  第 {} 轮 {}：{}".format(entry["attempt"], stage, detail))


def emit_environment_error(
    mode: str,
    json_mode: bool,
    account: Optional[str],
    message: str,
) -> int:
    print("错误：" + message, file=sys.stderr)
    if json_mode:
        emit_json(mode, account, [])
    return 2


def emit_progress(processed: int, total: int) -> None:
    if total > 1:
        print("已处理 {} / 共 {}".format(processed, total), file=sys.stderr, flush=True)


def repository_argument(value: str) -> str:
    if split_full_name(value) is None:
        raise argparse.ArgumentTypeError("仓库格式必须为 owner/name")
    return value


def account_argument(value: str) -> str:
    if not value or "/" in value or any(character.isspace() for character in value):
        raise argparse.ArgumentTypeError("账号必须非空、无空白且不含 /")
    return value


def binding_argument(value: str) -> BindingRequest:
    name, separator, ids = value.partition("=")
    if not separator or not split_full_name(name) or not re.fullmatch(
        r"[1-9][0-9]{0,19}:[1-9][0-9]{0,19}", ids
    ):
        raise argparse.ArgumentTypeError("上游确认格式必须为 owner/name=FORK_ID:UPSTREAM_ID")
    fork_id, upstream_id = ids.split(":")
    return BindingRequest(name, int(fork_id), int(upstream_id))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="检查或同步当前 GitHub 账号的自有 fork 默认分支。",
        allow_abbrev=False,
    )
    parser.add_argument("mode", choices=("check", "sync", "confirm-upstream"))
    parser.add_argument(
        "--repo",
        action="append",
        type=repository_argument,
        metavar="OWNER/NAME",
        help="限定仓库，可重复传入",
    )
    parser.add_argument(
        "--expect-account",
        type=account_argument,
        metavar="LOGIN",
        help="要求当前 GitHub 账号与指定值一致（不区分大小写）",
    )
    parser.add_argument(
        "--binding",
        action="append",
        type=binding_argument,
        metavar="OWNER/NAME=FORK_ID:UPSTREAM_ID",
        help="confirm-upstream 的仓库和来源确认，可重复传入",
    )
    parser.add_argument(
        "--confirm", action="store_true", help="明确确认同步指定账号下的指定 fork",
    )
    parser.add_argument("--json", action="store_true", help="stdout 输出 JSON，批量进度输出到 stderr")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.mode == "confirm-upstream":
        if not args.binding or not args.expect_account or args.repo:
            parser.error("confirm-upstream 须指定 --expect-account 和 --binding")
        if len({item.fork_id for item in args.binding}) != len(args.binding):
            parser.error("同一 fork 只能确认一次")
    elif args.binding:
        parser.error("--binding 只能用于 confirm-upstream")
    if args.mode == "sync":
        if not args.confirm or not args.expect_account or not args.repo:
            parser.error("请先用 check 核对范围。sync 需要 --confirm、--expect-account 和至少一个 --repo。")
    elif args.confirm:
        parser.error("--confirm 只能用于 sync")
    requested = unique_requested_repositories(args.repo)
    executable = shutil.which("gh")
    if not executable:
        return emit_environment_error(
            args.mode,
            args.json,
            None,
            "未找到 GitHub CLI（gh），请先完成 setup。",
        )

    hostname = (os.environ.get("GH_HOST") or "github.com").lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", hostname):
        return emit_environment_error(args.mode, args.json, None, "无法识别 GitHub 主机名。")
    cli = GitHubCLI(executable, hostname)
    account: Optional[str] = None
    try:
        user = cli.get_json(["user"])
        login = user.get("login")
        account_id = positive_id(user.get("id"))
        if not isinstance(login, str) or not login or account_id is None:
            raise GhError("invalid_response")
        account = login
    except GhError as exc:
        return emit_environment_error(
            args.mode,
            args.json,
            None,
            "无法获取当前 GitHub 账号（" + error_label(exc.kind) + "），请检查 setup 与登录状态。",
        )

    if args.expect_account is not None and account.lower() != args.expect_account.lower():
        return emit_environment_error(
            args.mode,
            args.json,
            account,
            "当前 GitHub 账号 {} 与预期账号 {} 不一致".format(
                account, args.expect_account
            ),
        )

    bindings = UpstreamBindings(hostname, account_id)
    results: List[Dict[str, Any]] = []
    if args.mode == "confirm-upstream":
        results = [confirm_upstream(cli, item, account, bindings) for item in args.binding]
    else:
        try:
            known = bindings.known() if args.mode == "check" and requested is None else {}
            entries = repository_entries(cli, requested, known)
        except (GhError, OSError) as exc:
            label = error_label(exc.kind) if isinstance(exc, GhError) else "读取本机记录失败"
            return emit_environment_error(
                args.mode, args.json, account,
                "获取自有 fork 列表失败（" + label + "），仓库结果可能不完整。",
            )

        total = len(entries)
        processed = 0
        emit_progress(processed, total)
        retries: List[Tuple[RepoInfo, Dict[str, Any]]] = []
        for entry in entries:
            result, retry_info = process_repository(cli, entry, account, args.mode, bindings)
            results.append(result)
            if retry_info is not None:
                retries.append((retry_info, result))
            else:
                processed += 1
                emit_progress(processed, total)

        for info, result in retries:
            requests = RepoRequests(cli, result, attempt=2)
            latest = recheck_target(requests, info, result, account, bindings, "retry_fork")
            if latest is not None:
                sync_round(requests, latest, result, account, bindings)
            processed += 1
            emit_progress(processed, total)

    summary = build_summary(args.mode, results)
    if args.json:
        emit_json(args.mode, account, results)
    else:
        emit_text(args.mode, account, results, summary)

    return 1 if summary["needs_attention"] else 0


if __name__ == "__main__":
    sys.exit(main())

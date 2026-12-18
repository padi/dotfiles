#!/usr/bin/env python3
"""Custom two-line status line for Antigravity CLI (`agy`), inspired by Claude Code.

Configure in ~/.gemini/antigravity-cli/settings.json:
  "statusLine": {
    "type": "command",
    "command": "~/.gemini/antigravity-cli/statusline.py",
    "enabled": true
  }
Or run inside `agy`:
  /statusline ~/.gemini/antigravity-cli/statusline.py
"""

from __future__ import annotations

import json
import os
import re
import sys

# ANSI color helpers
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
BLUE = "\033[34m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
MAGENTA = "\033[35m"
WHITE = "\033[37m"

# Icons
GEMINI_ICON = "\u2726"    # ✦ (Gemini sparkle)
ASTERISK_ICON = "\uf069"  #  nf-fa-asterisk (Claude / GPT)
GIT_ICON = "\uf113"       #  nf-fa-github_alt

SEP = f" {DIM}│{RESET} "


def color_for_pct(pct: float) -> str:
    if pct >= 80:
        return RED
    if pct >= 50:
        return YELLOW
    return GREEN


def fmt_tokens(count: int | float | None) -> str:
    if count is None:
        return "0"
    n = float(count)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(int(n))


def fmt_duration(seconds: int | float | None) -> str:
    if seconds is None or seconds <= 0:
        return ""
    s = int(seconds)
    days, rem = divmod(s, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d{hours}h"
    if hours > 0:
        return f"{hours}h{mins}m"
    return f"{mins}m" if mins > 0 else f"{s}s"


def make_bar(pct: float, width: int = 10) -> str:
    clamped = max(0.0, min(100.0, pct))
    filled = round((clamped / 100.0) * width)
    color = color_for_pct(clamped)
    return f"{color}{'█' * filled}{DIM}{'░' * (width - filled)}{RESET}"


def classify_bucket(key: str) -> tuple[str, str, str]:
    """Return (pool_id, pool_badge, window_label) for a quota bucket key."""
    k = key.lower()

    if any(w in k for w in ("gemini", "google", "hydrogen", "neon", "argon")):
        pool_id = "gemini"
        pool_badge = f"{BLUE}{GEMINI_ICON}{RESET}"
    elif re.search(r"(?:^|[^a-z0-9])3p(?:$|[^a-z0-9])", k) or any(
        w in k for w in ("third_party", "third-party", "claude", "gpt", "openai", "anthropic", "sonnet", "opus", "codex")
    ):
        pool_id = "claude"
        pool_badge = f"{MAGENTA}{ASTERISK_ICON}{RESET}"
    else:
        prefix = re.sub(r"(five_?hour|5h|weekly|seven_?day|7d|daily|24h)", "", k)
        prefix = re.sub(r"[_-]+", " ", prefix).strip()[:8]
        pool_id = prefix or "quota"
        pool_badge = f"{DIM}{prefix}{RESET}" if prefix else ""

    if "five" in k or "5h" in k:
        window = "5h"
    elif "week" in k or "seven" in k or "7d" in k:
        window = "7d"
    elif "day" in k or "24h" in k:
        window = "1d"
    else:
        window = re.sub(r"[_-]+", " ", k).strip()[:10]

    return pool_id, pool_badge, window


def format_quota_segments(quota: object) -> list[str]:
    """Group quota buckets by model pool and return one status segment per pool."""
    if not isinstance(quota, dict) or not quota:
        return []

    pools: dict[str, tuple[str, list[str]]] = {}
    for bucket_id, info in quota.items():
        if not isinstance(info, dict) or info.get("disabled"):
            continue
        rem_frac = info.get("remaining_fraction")
        if rem_frac is None:
            continue

        used_pct = max(0.0, min(100.0, (1.0 - float(rem_frac)) * 100.0))
        color = color_for_pct(used_pct)
        pool_id, pool_badge, window = classify_bucket(bucket_id)

        reset_str = fmt_duration(info.get("reset_in_seconds"))
        suffix = f" {DIM}({reset_str}){RESET}" if reset_str and used_pct >= 50 else ""
        entry = f"{DIM}{window}:{RESET}{color}{used_pct:.0f}%{RESET}{suffix}"

        if pool_id not in pools:
            pools[pool_id] = (pool_badge, [])
        pools[pool_id][1].append(entry)

    pool_order = {"gemini": 0, "claude": 1}
    ordered_pools = sorted(pools.items(), key=lambda item: pool_order.get(item[0], 2))

    segments: list[str] = []
    for _, (pool_badge, entries) in ordered_pools:
        joined = " ".join(entries)
        segments.append(f"{pool_badge} {joined}".strip() if pool_badge else joined)
    return segments


def format_status_line(data: dict) -> str:
    # --- Line 1: Model + state | Workspace + Git ---
    line1_segments: list[str] = []

    model_obj = data.get("model")
    if isinstance(model_obj, dict):
        model_name = model_obj.get("display_name") or model_obj.get("id") or "Antigravity"
        effort = model_obj.get("effort")
        if effort and str(effort).lower() not in model_name.lower():
            model_name = f"{model_name} ({effort})"
    elif isinstance(model_obj, str) and model_obj:
        model_name = model_obj
    else:
        model_name = "Antigravity"

    state = data.get("agent_state")
    state_badge = ""
    if state and state not in ("idle", ""):
        state_colors = {
            "working": CYAN,
            "thinking": MAGENTA,
            "tool_use": BLUE,
            "reviewing": YELLOW,
            "error": RED,
        }
        sc = state_colors.get(str(state), DIM)
        state_badge = f" {sc}[{state}]{RESET}"

    line1_segments.append(f"{BOLD}{WHITE}{model_name}{RESET}{state_badge}")

    cwd = data.get("cwd") or (
        data.get("workspace", {}).get("current_dir")
        if isinstance(data.get("workspace"), dict)
        else None
    )
    vcs = data.get("vcs") or data.get("git") or {}
    branch = vcs.get("branch") if isinstance(vcs, dict) else None
    dirty = bool(vcs.get("dirty")) if isinstance(vcs, dict) else False

    if cwd or branch:
        folder = os.path.basename(str(cwd).rstrip("/")) or str(cwd) if cwd else ""
        dirty_mark = f"{YELLOW}*{RESET}" if dirty else ""
        branch_part = f" {DIM}({RESET}{MAGENTA}{branch}{RESET}{dirty_mark}{DIM}){RESET}" if branch else ""
        loc = f"{BLUE}{GIT_ICON} {folder}{RESET}{branch_part}".strip()
        line1_segments.append(loc)

    # --- Line 2: Context bar | Tokens | Quota pools ---
    line2_segments: list[str] = []

    cw = data.get("context_window") or {}
    if isinstance(cw, dict):
        used_pct = float(cw.get("used_percentage") or 0.0)
        cw_size = cw.get("context_window_size")
        bar = make_bar(used_pct, width=10)
        pct_color = color_for_pct(used_pct)

        ratio = ""
        if cw_size and float(cw_size) > 0:
            used_tok = float(cw_size) * (used_pct / 100.0)
            ratio = f" {DIM}({fmt_tokens(used_tok)}/{fmt_tokens(cw_size)}){RESET}"

        line2_segments.append(f"{DIM}Ctx{RESET} {bar} {pct_color}{used_pct:.1f}%{RESET}{ratio}")

        in_tok = cw.get("total_input_tokens")
        out_tok = cw.get("total_output_tokens")
        if in_tok is None and isinstance(cw.get("current_usage"), dict):
            in_tok = cw["current_usage"].get("input_tokens")
            out_tok = cw["current_usage"].get("output_tokens")

        if in_tok is not None or out_tok is not None:
            line2_segments.append(
                f"{CYAN}↑{fmt_tokens(in_tok)}{RESET} {CYAN}↓{fmt_tokens(out_tok)}{RESET}"
            )

    line2_segments.extend(format_quota_segments(data.get("quota")))

    line1 = SEP.join(line1_segments)
    line2 = SEP.join(line2_segments)
    return f"{line1}\n{line2}" if line2 else line1


SAMPLE_PAYLOAD = {
    "model": {"id": "gemini-4-hydrogen", "display_name": "Gemini 4 Hydrogen (Medium)"},
    "agent_state": "working",
    "cwd": "/Users/hawk/Documents/Projects/experiments/agy-sandbox",
    "vcs": {"branch": "main", "dirty": True},
    "context_window": {
        "context_window_size": 1048576,
        "used_percentage": 24.6,
        "total_input_tokens": 184200,
        "total_output_tokens": 12450,
    },
    "quota": {
        "gemini_five_hour": {"remaining_fraction": 0.82, "reset_in_seconds": 9120},
        "gemini_weekly": {"remaining_fraction": 0.45, "reset_in_seconds": 172800},
        "claude_five_hour": {"remaining_fraction": 0.90, "reset_in_seconds": 12000},
        "claude_weekly": {"remaining_fraction": 0.70, "reset_in_seconds": 259200},
    },
}


def main() -> None:
    if "--test" in sys.argv:
        print(format_status_line(SAMPLE_PAYLOAD))
        return

    try:
        raw = sys.stdin.read().strip()
        if not raw:
            print(f"{DIM}✦ Antigravity{RESET}")
            return
        data = json.loads(raw)
        print(format_status_line(data))
    except Exception:
        print(f"{DIM}✦ Antigravity{RESET}")


if __name__ == "__main__":
    main()

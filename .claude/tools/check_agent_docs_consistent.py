#!/usr/bin/env python3
"""检查 CLAUDE.md 与 AGENTS.md 的镜像正文及关键研究边界。"""

from __future__ import annotations

import sys
from pathlib import Path


REQUIRED_SHARED_MARKERS = (
    "同步镜像",
    "真实测试集",
    "只读",
    "GovDoc-SaaS",
    "research-wiki/design/",
)


def _body_without_title(text: str) -> str:
    """移除首行标题，返回需要逐字一致的共享正文。"""
    lines = text.splitlines()
    return "\n".join(lines[1:]).strip()


def main() -> int:
    """检查两个入口文件的标题、共享标记和镜像正文。"""
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    claude_path = root / "CLAUDE.md"
    agents_path = root / "AGENTS.md"
    missing_files = [
        str(path.relative_to(root))
        for path in (claude_path, agents_path)
        if not path.is_file()
    ]
    if missing_files:
        print(f"缺少入口文件：{', '.join(missing_files)}")
        return 1

    claude_text = claude_path.read_text(encoding="utf-8")
    agents_text = agents_path.read_text(encoding="utf-8")
    errors: list[str] = []

    if not claude_text.startswith("# CLAUDE.md\n"):
        errors.append("CLAUDE.md 标题必须是 # CLAUDE.md")
    if not agents_text.startswith("# AGENTS.md\n"):
        errors.append("AGENTS.md 标题必须是 # AGENTS.md")

    for marker in REQUIRED_SHARED_MARKERS:
        for name, content in (("CLAUDE.md", claude_text), ("AGENTS.md", agents_text)):
            if marker not in content:
                errors.append(f"{name} 缺少共享规范标记：{marker}")

    if _body_without_title(claude_text) != _body_without_title(agents_text):
        errors.append("CLAUDE.md 与 AGENTS.md 的正文不一致")

    if errors:
        for error in errors:
            print(f"✗ {error}")
        return 1

    print("✓ CLAUDE.md 与 AGENTS.md 正文镜像一致，关键研究边界已声明")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

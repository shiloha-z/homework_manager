from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field

from app.models import SubmissionRule
from app.worker.email_parser import ParsedEmail


@dataclass
class CheckResult:
    rule_name: str
    passed: bool
    detail: str


@dataclass
class RuleCheckResults:
    results: list[CheckResult] = field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def failures(self) -> list[CheckResult]:
        return [r for r in self.results if not r.passed]

    def add(self, rule_name: str, passed: bool, detail: str = "") -> None:
        self.results.append(CheckResult(rule_name=rule_name, passed=passed, detail=detail))


def check_submission_rules(
    parsed: ParsedEmail,
    rules: SubmissionRule,
    assignment_title: str,
) -> RuleCheckResults:
    """Run all deterministic rule checks against a parsed email submission."""
    results = RuleCheckResults()

    # 1. Student identity: must have name AND student_id
    if not parsed.student_name and not parsed.student_id:
        results.add(
            "student_identity",
            False,
            "邮件正文或主题中必须包含姓名和学号，当前两项均未找到。",
        )
    elif not parsed.student_name:
        results.add(
            "student_identity",
            False,
            "邮件正文或主题中未找到姓名。请注明姓名（如：姓名：张三）。",
        )
    elif not parsed.student_id:
        results.add(
            "student_identity",
            False,
            "邮件正文或主题中未找到学号。请注明学号（8-12位数字）。",
        )
    else:
        results.add("student_identity", True, f"姓名：{parsed.student_name}，学号：{parsed.student_id}")

    # 2. Deadline check
    if rules.deadline:
        now = datetime.datetime.now(datetime.timezone.utc)
        if rules.deadline.tzinfo is None:
            deadline_aware = rules.deadline.replace(tzinfo=datetime.timezone.utc)
        else:
            deadline_aware = rules.deadline

        is_late = now > deadline_aware
        if is_late and not rules.allow_late:
            results.add(
                "deadline",
                False,
                f"作业截止时间为 {deadline_aware.strftime('%Y-%m-%d %H:%M UTC')}，当前时间已超期，且不允许补交。",
            )
        elif is_late:
            results.add(
                "deadline",
                True,
                f"超期提交，但该作业允许补交。截止时间：{deadline_aware.strftime('%Y-%m-%d %H:%M UTC')}",
            )
        else:
            results.add(
                "deadline",
                True,
                f"在截止时间前提交。截止时间：{deadline_aware.strftime('%Y-%m-%d %H:%M UTC')}",
            )
    else:
        results.add("deadline", True, "无截止时间限制")

    # 3. File count check
    file_count = len(parsed.attachments)
    if rules.min_files is not None and file_count < rules.min_files:
        results.add(
            "file_count",
            False,
            f"附件数量不足：需要至少 {rules.min_files} 个文件，实际收到 {file_count} 个。",
        )
    elif rules.max_files is not None and file_count > rules.max_files:
        results.add(
            "file_count",
            False,
            f"附件数量超出限制：最多允许 {rules.max_files} 个文件，实际收到 {file_count} 个。",
        )
    else:
        results.add("file_count", True, f"附件数量：{file_count}")

    # 4. File extension and size checks (per file)
    for att in parsed.attachments:
        ext = att.filename.rsplit(".", 1)[-1].lower() if "." in att.filename else ""

        # Extension check
        if rules.allowed_extensions:
            if ext not in [e.lower().lstrip(".") for e in rules.allowed_extensions]:
                results.add(
                    f"file_type:{att.filename}",
                    False,
                    f"文件 '{att.filename}' 的类型 .{ext} 不在允许列表中：{rules.allowed_extensions}",
                )
            else:
                results.add(
                    f"file_type:{att.filename}",
                    True,
                    f"'{att.filename}' 类型 .{ext} 合规",
                )

        # Size check
        if rules.max_file_size_bytes is not None and att.size_bytes > rules.max_file_size_bytes:
            size_mb = att.size_bytes / (1024 * 1024)
            max_mb = rules.max_file_size_bytes / (1024 * 1024)
            results.add(
                f"file_size:{att.filename}",
                False,
                f"文件 '{att.filename}' 大小 {size_mb:.1f}MB 超过限制 {max_mb:.1f}MB",
            )
        else:
            results.add(
                f"file_size:{att.filename}",
                True,
                f"'{att.filename}' 大小 {att.size_bytes} bytes 合规",
            )

        # Filename pattern check
        if rules.filename_pattern:
            try:
                pattern = re.compile(rules.filename_pattern)
                if not pattern.search(att.filename):
                    results.add(
                        f"filename_pattern:{att.filename}",
                        False,
                        f"文件 '{att.filename}' 不符合命名规则：{rules.filename_pattern}",
                    )
                else:
                    results.add(
                        f"filename_pattern:{att.filename}",
                        True,
                        f"'{att.filename}' 命名合规",
                    )
            except re.error:
                results.add(
                    f"filename_pattern:{att.filename}",
                    True,
                    f"命名规则正则表达式无效，跳过检查",
                )

    return results

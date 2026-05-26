from __future__ import annotations

import logging

from openai import AsyncOpenAI

from app.config import settings

logger = logging.getLogger(__name__)

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            api_key=settings.agent_api_key,
            base_url=settings.agent_base_url,
        )
    return _client


REJECTION_PROMPT = """你是一个作业提交系统的助手。你收到一份不符合规范的作业提交，需要给学生写一封友好的退回邮件。

作业名称：{assignment_title}
学生姓名：{student_name}
学生学号：{student_id}

以下是不符合规范的检查项：
{check_failures}

请用中文写一封简短的邮件回复（200字以内），包括：
1. 称呼学生姓名
2. 说明作业提交有问题
3. 逐一列出不符合规范的地方及正确做法
4. 提醒重新发送邮件提交

直接输出邮件正文，不要包含邮件头。"""


async def generate_rejection_reply(
    assignment_title: str,
    student_name: str,
    student_id: str,
    failures: list[str],
) -> str:
    """Generate a friendly rejection reply using the AI agent."""
    client = _get_client()

    failures_text = "\n".join(f"- {f}" for f in failures)

    prompt = REJECTION_PROMPT.format(
        assignment_title=assignment_title,
        student_name=student_name,
        student_id=student_id,
        check_failures=failures_text,
    )

    try:
        response = await client.chat.completions.create(
            model=settings.agent_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=500,
            temperature=0.7,
        )
        content = response.choices[0].message.content
        return content.strip() if content else _fallback_reply(student_name, failures_text)
    except Exception:
        logger.exception("AI agent failed to generate reply, using fallback")
        return _fallback_reply(student_name, failures_text)


def _fallback_reply(student_name: str, failures_text: str) -> str:
    return (
        f"{student_name} 同学，你好。\n\n"
        f"你提交的作业存在以下问题：\n\n"
        f"{failures_text}\n\n"
        f"请修改后重新发送邮件提交。如有疑问，请联系任课老师。"
    )


ACCEPTANCE_PROMPT = """你是一个作业提交系统的助手。学生成功提交了作业，需要写一封简短的确认邮件。

作业名称：{assignment_title}
学生姓名：{student_name}
学生学号：{student_id}
提交文件：{files}

请用中文写一封简短的确认邮件（150字以内），包括：
1. 称呼学生姓名
2. 确认已收到作业提交
3. 列出收到的文件名
4. 提醒如有问题请联系助教

直接输出邮件正文，不要包含邮件头。"""


async def generate_acceptance_reply(
    assignment_title: str,
    student_name: str,
    student_id: str,
    files: list[str],
) -> str:
    """Generate a friendly acceptance confirmation."""
    client = _get_client()
    files_text = ", ".join(files) if files else "无附件"

    prompt = ACCEPTANCE_PROMPT.format(
        assignment_title=assignment_title,
        student_name=student_name,
        student_id=student_id,
        files=files_text,
    )

    try:
        response = await client.chat.completions.create(
            model=settings.agent_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=400,
            temperature=0.7,
        )
        content = response.choices[0].message.content
        return content.strip() if content else _acceptance_fallback(student_name, assignment_title, files_text)
    except Exception:
        logger.exception("AI agent failed to generate acceptance reply, using fallback")
        return _acceptance_fallback(student_name, assignment_title, files_text)


def _acceptance_fallback(student_name: str, assignment_title: str, files_text: str) -> str:
    return (
        f"{student_name} 同学，你好。\n\n"
        f"你的作业「{assignment_title}」已成功提交，收到文件：{files_text}。\n\n"
        f"如有疑问，请联系助教。"
    )

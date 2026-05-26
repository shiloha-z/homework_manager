from __future__ import annotations

import datetime
from typing import Any

from pydantic import BaseModel, Field


# ── Course ──
class CourseCreate(BaseModel):
    name: str
    code: str
    description: str | None = None


class CourseOut(BaseModel):
    id: int
    name: str
    code: str
    description: str | None = None
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


# ── Class ──
class ClassCreate(BaseModel):
    name: str


class ClassOut(BaseModel):
    id: int
    name: str
    course_id: int
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


# ── Student ──
class StudentCreate(BaseModel):
    student_id: str
    name: str
    email: str | None = None
    course_id: int
    class_id: int | None = None
    group_number: str | None = None


class StudentImportRow(BaseModel):
    student_id: str
    name: str
    email: str | None = None
    class_name: str | None = None
    group_number: str | None = None


class StudentImportRequest(BaseModel):
    course_id: int
    students: list[StudentImportRow]


class StudentOut(BaseModel):
    id: int
    student_id: str
    name: str
    email: str | None = None
    course_id: int
    class_id: int | None = None
    class_name: str | None = None
    group_number: str | None = None
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


# ── Assignment ──
class AssignmentCreate(BaseModel):
    title: str
    description: str | None = None
    course_id: int


class AssignmentOut(BaseModel):
    id: int
    title: str
    description: str | None = None
    course_id: int
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


# ── SubmissionRule ──
class SubmissionRuleSet(BaseModel):
    allowed_extensions: list[str] | None = None
    max_file_size_bytes: int | None = None
    min_files: int | None = None
    max_files: int | None = None
    filename_pattern: str | None = None
    deadline: datetime.datetime | None = None
    allow_late: bool = False


class SubmissionRuleOut(BaseModel):
    id: int
    assignment_id: int
    allowed_extensions: list[str] | None = None
    max_file_size_bytes: int | None = None
    min_files: int | None = None
    max_files: int | None = None
    filename_pattern: str | None = None
    deadline: datetime.datetime | None = None
    allow_late: bool = False
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


# ── Submission ──
class SubmissionFileOut(BaseModel):
    id: int
    original_filename: str
    file_size_bytes: int
    mime_type: str | None = None
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


class ReviewResultOut(BaseModel):
    id: int
    rule_name: str
    passed: bool
    detail: str | None = None

    model_config = {"from_attributes": True}


class SubmissionOut(BaseModel):
    id: int
    assignment_id: int
    student_id: int
    email_message_id: int
    submitted_at: datetime.datetime
    is_late: bool
    status: str
    files: list[SubmissionFileOut] = []
    review_results: list[ReviewResultOut] = []

    model_config = {"from_attributes": True}


class SubmissionListOut(BaseModel):
    items: list[SubmissionOut]
    total: int


# ── EmailMessage ──
class EmailMessageOut(BaseModel):
    id: int
    imap_uid: str
    message_id: str | None = None
    from_address: str
    subject: str
    received_at: datetime.datetime | None = None
    processed: bool
    processing_status: str
    error_message: str | None = None

    model_config = {"from_attributes": True}


# ── ReplyLog ──
class ReplyLogOut(BaseModel):
    id: int
    submission_id: int | None = None
    email_message_id: int | None = None
    to_address: str
    subject: str
    body: str
    status: str = "sent"
    error_message: str | None = None
    sent_at: datetime.datetime

    model_config = {"from_attributes": True}


# ── Admin ──
class RetryRequest(BaseModel):
    email_message_id: int


class RetryResponse(BaseModel):
    email_message_id: int
    success: bool
    detail: str

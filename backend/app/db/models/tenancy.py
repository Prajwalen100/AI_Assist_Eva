"""Tenancy and identity: colleges, users, departments, subjects, students."""
import uuid
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Index
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.types import GUID, JSONB, UTCDateTime


class College(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "colleges"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    city: Mapped[Optional[str]] = mapped_column(String(128))
    state: Mapped[Optional[str]] = mapped_column(String(128))
    university_affiliation: Mapped[Optional[str]] = mapped_column(String(255))
    contact_email: Mapped[Optional[str]] = mapped_column(String(255))
    logo_path: Mapped[Optional[str]] = mapped_column(String(512))
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    departments: Mapped[List["Department"]] = relationship(back_populates="college")
    users: Mapped[List["User"]] = relationship(back_populates="college")


class User(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        Index("ix_users_college_role", "college_id", "role"),
    )

    # Nullable only for super_admin, who sits above any single college.
    college_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    can_publish_results: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)

    college: Mapped[Optional["College"]] = relationship(back_populates="users")


class Department(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("college_id", "code", name="uq_departments_college_code"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Departments appear on marksheets, which are produced in Hindi, so they
    # carry a Hindi name like every other named entity in the schema.
    name_hindi: Mapped[Optional[str]] = mapped_column(String(255))
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    head_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    college: Mapped["College"] = relationship(back_populates="departments")
    subjects: Mapped[List["Subject"]] = relationship(back_populates="department")


class Subject(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "subjects"
    __table_args__ = (
        UniqueConstraint("college_id", "code", name="uq_subjects_college_code"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    department_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("departments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    name_hindi: Mapped[Optional[str]] = mapped_column(String(255))
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    # "sociology" | "psychology" - drives which evaluation guidance is injected.
    discipline: Mapped[str] = mapped_column(String(64), nullable=False, default="sociology")
    semester: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    department: Mapped["Department"] = relationship(back_populates="subjects")


class Student(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("college_id", "roll_number", name="uq_students_college_roll"),
        Index("ix_students_college_dept", "college_id", "department_id"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    department_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("departments.id", ondelete="CASCADE"), nullable=False
    )
    # Present when the student has a login; absent for records managed purely
    # by the examination office.
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), unique=True
    )
    roll_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    enrollment_number: Mapped[Optional[str]] = mapped_column(String(64))
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name_hindi: Mapped[Optional[str]] = mapped_column(String(255))
    semester: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    admission_year: Mapped[Optional[int]] = mapped_column(Integer)
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

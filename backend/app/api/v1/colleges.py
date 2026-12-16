"""College, department, subject and student administration."""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    assert_same_college, get_current_user, get_request_context, require_teacher, scoped_query, tenant_college_id,
)
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.db.models import College, Department, Student, Subject, User
from app.db.session import get_db
from app.schemas.common import Page
from app.schemas.examination import (
    CollegeCreate, CollegeOut, DepartmentCreate, DepartmentOut, StudentCreate,
    StudentOut, SubjectCreate, SubjectOut,
)
from app.services import audit

router = APIRouter(tags=["colleges"])


@router.post("/colleges", response_model=CollegeOut, status_code=201)
def create_college(
    payload: CollegeCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> College:
    if db.scalars(
        select(College).where(func.upper(College.code) == payload.code.upper())
    ).first():
        raise ConflictError(f"A college with code {payload.code!r} already exists")
    college = College(**payload.model_dump())
    db.add(college)
    db.flush()
    audit.record(
        db, action="college.created", entity_type="college", entity_id=college.id,
        actor=actor, college_id=college.id, summary=f"Created {college.name}",
        after_state=payload.model_dump(), request_context=get_request_context(request),
    )
    db.commit()
    return college


@router.get("/colleges", response_model=List[CollegeOut])
def list_colleges(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> List[College]:
    """Super admins see every college; everyone else sees only their own."""
    stmt = select(College).where(College.is_active.is_(True)).order_by(College.name)
    stmt = stmt.where(College.id == user.college_id)
    return list(db.scalars(stmt).all())


@router.get("/colleges/{college_id}", response_model=CollegeOut)
def get_college(
    college_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> College:
    college = db.get(College, college_id)
    if college is None:
        raise NotFoundError("College not found")
    assert_same_college(user, college.id)
    return college


# ----------------------------------------------------------- departments

@router.post("/departments", response_model=DepartmentOut, status_code=201)
def create_department(
    payload: DepartmentCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Department:
    college_id = tenant_college_id(actor)
    if college_id is None:
        raise ValidationError(
            "A super admin must act within a college; sign in as a college "
            "administrator to manage departments"
        )
    if db.scalars(
        select(Department).where(
            Department.college_id == college_id,
            func.upper(Department.code) == payload.code.upper(),
        )
    ).first():
        raise ConflictError(f"Department code {payload.code!r} already exists")
    department = Department(college_id=college_id, **payload.model_dump())
    db.add(department)
    db.flush()
    audit.record(
        db, action="department.created", entity_type="department",
        entity_id=department.id, actor=actor, college_id=college_id,
        summary=f"Created department {department.name}",
        request_context=get_request_context(request),
    )
    db.commit()
    return department


@router.get("/departments", response_model=List[DepartmentOut])
def list_departments(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> List[Department]:
    stmt = scoped_query(
        select(Department).where(Department.is_active.is_(True)), Department, user
    ).order_by(Department.name)
    return list(db.scalars(stmt).all())


# -------------------------------------------------------------- subjects

@router.post("/subjects", response_model=SubjectOut, status_code=201)
def create_subject(
    payload: SubjectCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Subject:
    department = db.get(Department, payload.department_id)
    if department is None:
        raise NotFoundError("Department not found")
    assert_same_college(actor, department.college_id)
    if db.scalars(
        select(Subject).where(
            Subject.college_id == department.college_id,
            func.upper(Subject.code) == payload.code.upper(),
        )
    ).first():
        raise ConflictError(f"Subject code {payload.code!r} already exists")

    subject = Subject(college_id=department.college_id, **payload.model_dump())
    db.add(subject)
    db.flush()
    audit.record(
        db, action="subject.created", entity_type="subject", entity_id=subject.id,
        actor=actor, college_id=subject.college_id,
        summary=f"Created subject {subject.name} ({subject.discipline})",
        request_context=get_request_context(request),
    )
    db.commit()
    return subject


@router.get("/subjects", response_model=List[SubjectOut])
def list_subjects(
    department_id: Optional[uuid.UUID] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> List[Subject]:
    stmt = scoped_query(
        select(Subject).where(Subject.is_active.is_(True)), Subject, user
    )
    if department_id:
        stmt = stmt.where(Subject.department_id == department_id)
    return list(db.scalars(stmt.order_by(Subject.name)).all())


# -------------------------------------------------------------- students

@router.post("/students", response_model=StudentOut, status_code=201)
def create_student(
    payload: StudentCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Student:
    department = db.get(Department, payload.department_id)
    if department is None:
        raise NotFoundError("Department not found")
    assert_same_college(actor, department.college_id)
    if db.scalars(
        select(Student).where(
            Student.college_id == department.college_id,
            Student.roll_number == payload.roll_number,
        )
    ).first():
        raise ConflictError(
            f"Roll number {payload.roll_number!r} is already registered in this college"
        )

    student = Student(college_id=department.college_id, **payload.model_dump())
    db.add(student)
    db.flush()
    audit.record(
        db, action="student.created", entity_type="student", entity_id=student.id,
        actor=actor, college_id=student.college_id,
        summary=f"Registered {student.roll_number}",
        request_context=get_request_context(request),
    )
    db.commit()
    return student


@router.get("/students", response_model=Page[StudentOut])
def list_students(
    department_id: Optional[uuid.UUID] = None,
    search: Optional[str] = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page:
    stmt = scoped_query(select(Student), Student, user)
    if department_id:
        stmt = stmt.where(Student.department_id == department_id)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            Student.roll_number.ilike(pattern) | Student.full_name.ilike(pattern)
        )
    total = db.scalar(
        select(func.count()).select_from(stmt.subquery())
    ) or 0
    rows = db.scalars(
        stmt.order_by(Student.roll_number).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return Page[StudentOut](
        items=[StudentOut.model_validate(r) for r in rows],
        total=total, page=page, page_size=page_size,
    )

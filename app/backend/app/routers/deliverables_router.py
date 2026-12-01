import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.config import settings
from app.deliverables import claim_generation, start_base_generation, start_targeted_generation
from app.models import Deliverable, Posting, Session, User
from app.prompts import get_profile_metadata
from app.schemas import DeliverableResponse, DeliverableWithContext, TargetRequest
from app.storage import content_disposition, resolve_inside

router = APIRouter()

ALREADY_RUNNING = "Documents are already being generated for this candidate."


def _served_path(deliverable: Deliverable) -> Path:
    """The file behind a row, only if it exists inside DELIVERABLES_DIR. Never leaks the path."""
    try:
        path = resolve_inside(settings.DELIVERABLES_DIR, deliverable.file_path)
    except (ValueError, OSError):
        raise HTTPException(status_code=404, detail="File not found")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return path


def _build_slug_to_role() -> dict[str, str]:
    return {p["slug"]: p["name"] for p in get_profile_metadata()}


@router.get("", response_model=list[DeliverableWithContext])
async def list_deliverables(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    slug_to_role = _build_slug_to_role()

    if user.role == "admin":
        result = await db.execute(
            select(Deliverable, Session, User)
            .join(Session, Deliverable.session_id == Session.id)
            .join(User, Session.user_id == User.id)
            .order_by(Deliverable.created_at.desc())
        )
        rows = result.all()
    else:
        session_result = await db.execute(
            select(Session.id).where(Session.user_id == user.id)
        )
        session_ids = [row[0] for row in session_result.all()]
        if not session_ids:
            return []
        result = await db.execute(
            select(Deliverable, Session, User)
            .join(Session, Deliverable.session_id == Session.id)
            .join(User, Session.user_id == User.id)
            .where(Deliverable.session_id.in_(session_ids))
            .order_by(Deliverable.created_at.desc())
        )
        rows = result.all()

    output = []
    for deliverable, session, candidate in rows:
        target_role = slug_to_role.get(session.profile_slug or "", "") or "General"
        output.append(
            DeliverableWithContext(
                id=deliverable.id,
                session_id=deliverable.session_id,
                type=deliverable.type,
                filename=deliverable.filename,
                created_at=deliverable.created_at,
                candidate_name=candidate.name,
                target_role=target_role,
            )
        )
    return output


@router.get("/{deliverable_id}/download")
async def download_deliverable(
    deliverable_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Deliverable).where(Deliverable.id == deliverable_id)
    )
    deliverable = result.scalar_one_or_none()
    if not deliverable:
        raise HTTPException(status_code=404, detail="Deliverable not found")

    # Check access: admin can download any, candidate only their own
    if user.role == "candidate":
        session_result = await db.execute(
            select(Session).where(
                Session.id == deliverable.session_id, Session.user_id == user.id
            )
        )
        if not session_result.scalar_one_or_none():
            raise HTTPException(status_code=403, detail="Access denied")

    path = _served_path(deliverable)
    return FileResponse(
        path,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": content_disposition(deliverable.filename),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{deliverable_id}/preview")
async def preview_deliverable(
    deliverable_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Deliverable).where(Deliverable.id == deliverable_id)
    )
    deliverable = result.scalar_one_or_none()
    if not deliverable:
        raise HTTPException(status_code=404, detail="Deliverable not found")

    # Check access
    if user.role == "candidate":
        session_result = await db.execute(
            select(Session).where(
                Session.id == deliverable.session_id, Session.user_id == user.id
            )
        )
        if not session_result.scalar_one_or_none():
            raise HTTPException(status_code=403, detail="Access denied")

    path = _served_path(deliverable)

    # Only allow preview for text-based files
    ext = path.suffix.lower()
    if ext not in (".md", ".html", ".txt"):
        raise HTTPException(status_code=400, detail="File type not previewable")

    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    content_type = "text/html" if ext == ".html" else "text/markdown"
    return JSONResponse(
        {"content": content, "content_type": content_type, "filename": deliverable.filename},
        headers={
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/generate", status_code=202)
async def trigger_generation(
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    result = await db.execute(select(Session).where(Session.id == session_id))
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    claim = await claim_generation(db, session.id)
    if claim is None:
        raise HTTPException(status_code=409, detail=ALREADY_RUNNING)
    start_base_generation(session.id, claim)
    return {"detail": "Document generation started", "generation_status": "running"}


@router.post("/target", status_code=202)
async def trigger_targeting(
    body: TargetRequest,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    result = await db.execute(select(Session).where(Session.id == body.session_id))
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    claim = await claim_generation(db, session.id, "targeted")
    if claim is None:
        raise HTTPException(status_code=409, detail=ALREADY_RUNNING)

    try:
        posting = Posting(
            session_id=session.id,
            company=body.company,
            role=body.role,
            posting_text=body.posting_text,
            include_cover_letter=body.include_cover_letter,
        )
        db.add(posting)
        await db.flush()
        posting_id = posting.id
        # Fenced by the claim: if this request stalled long enough for a retry to take
        # over, it must not touch the newer run's posting or status.
        await db.execute(
            update(Session)
            .where(Session.id == session.id, Session.generation_started_at == claim)
            .values(generation_posting_id=posting_id)
        )
        await db.commit()
    except Exception:
        await db.rollback()
        await db.execute(
            update(Session)
            .where(Session.id == session.id, Session.generation_started_at == claim)
            .values(generation_status="idle")
        )
        await db.commit()
        raise
    start_targeted_generation(session.id, posting_id, body.include_cover_letter, claim)
    return {"detail": "Targeting started", "generation_status": "running"}


@router.post("/target/{posting_id}/retry", status_code=202)
async def retry_targeting(
    posting_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Re-run a targeted generation for an existing posting (reuses its staged text)."""
    posting = (await db.execute(select(Posting).where(Posting.id == posting_id))).scalar_one_or_none()
    if posting is None:
        raise HTTPException(status_code=404, detail="Job posting not found")
    claim = await claim_generation(db, posting.session_id, "targeted", posting.id)
    if claim is None:
        raise HTTPException(status_code=409, detail=ALREADY_RUNNING)
    start_targeted_generation(posting.session_id, posting.id, posting.include_cover_letter, claim)
    return {"detail": "Targeting started", "generation_status": "running"}

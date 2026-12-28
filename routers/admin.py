import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from database import get_db
from routers.auth import is_pending, require_superadmin
import models

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])


def _company_and_users(cid: int, db: Session):
    c = db.query(models.Company).filter_by(id=cid).first()
    if not c: raise HTTPException(404, "업체를 찾을 수 없습니다")
    return c, db.query(models.User).filter_by(company_id=cid).order_by(models.User.id).all()


@router.get("/companies")
def list_companies(_=Depends(require_superadmin), db: Session = Depends(get_db)):
    rows = db.query(models.Company).all()
    out = []
    for c in rows:
        users = db.query(models.User).filter_by(company_id=c.id).order_by(models.User.id).all()
        pending = is_pending(c, users)
        docs = (db.query(models.Quotation).filter_by(company_id=c.id).count()
                + db.query(models.Contract).filter_by(company_id=c.id).count()
                + db.query(models.Order).filter_by(company_id=c.id).count()
                + db.query(models.TaxInvoice).filter_by(company_id=c.id).count())
        out.append({"id": c.id, "name": c.name, "biz_no": c.biz_no, "plan": c.plan,
                    "active": c.active, "created_at": c.created_at, "users": len(users), "documents": docs,
                    "pending": pending,
                    # 누가 신청했는지는 승인할 때만 필요하다
                    "applicant": {"name": users[0].name, "email": users[0].email} if pending else None})
    return out


class PlanIn(BaseModel):
    plan: str


@router.patch("/companies/{cid}/plan")
def set_plan(cid: int, body: PlanIn, _=Depends(require_superadmin), db: Session = Depends(get_db)):
    c = db.query(models.Company).filter_by(id=cid).first()
    if not c: raise HTTPException(404, "업체를 찾을 수 없습니다")
    c.plan = body.plan; db.commit()
    return {"ok": True}


@router.patch("/companies/{cid}/active")
def toggle_active(cid: int, _=Depends(require_superadmin), db: Session = Depends(get_db)):
    c, users = _company_and_users(cid, db)
    if is_pending(c, users):
        raise HTTPException(409, "승인 대기 중인 업체입니다. 가입 신청에서 승인하거나 거절하세요")
    c.active = not c.active; db.commit()
    return {"ok": True, "active": c.active}


@router.post("/companies/{cid}/approve")
def approve_company(cid: int, _=Depends(require_superadmin), db: Session = Depends(get_db)):
    c, users = _company_and_users(cid, db)
    if not is_pending(c, users):
        raise HTTPException(409, "승인 대기 중인 업체가 아닙니다")
    c.active = True
    for u in users:
        u.active = True
    db.commit()
    logger.info("[ADMIN] 가입 승인 — 업체 %s", cid)
    return {"ok": True}


@router.post("/companies/{cid}/reject")
def reject_company(cid: int, _=Depends(require_superadmin), db: Session = Depends(get_db)):
    """신청을 지운다. 승인된 적이 없어 업무 자료가 없는 업체만 지울 수 있다."""
    c, users = _company_and_users(cid, db)
    if not is_pending(c, users):
        raise HTTPException(409, "승인 대기 중인 업체가 아닙니다")
    for u in users:
        db.delete(u)
    db.flush()
    db.delete(c); db.commit()
    logger.info("[ADMIN] 가입 거절 — 업체 %s", cid)
    return {"ok": True}

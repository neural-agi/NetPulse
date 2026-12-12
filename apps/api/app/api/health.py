from fastapi import APIRouter, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from app.db.session import check_database_connection
router = APIRouter(prefix="/health", tags=["health"])

@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "alive"}

@router.get("/ready")
def ready() -> dict[str, str]:
    try:
        check_database_connection()
    except SQLAlchemyError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={"status": "unavailable", "dependency": "database"}) from None
    return {"status": "ready"}

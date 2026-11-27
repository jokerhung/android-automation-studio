"""Phone Farm batches. Access follows the same boundary as ``/api/run``."""

from fastapi import APIRouter, HTTPException

try:
    from admin_console.schemas.farm_schema import FarmBatchCreate
    from admin_console.services.farm_batch_service import FarmError, farm_batch_service
except ImportError:
    from apps.admin_console.schemas.farm_schema import FarmBatchCreate
    from apps.admin_console.services.farm_batch_service import FarmError, farm_batch_service

router = APIRouter(prefix="/api/farm", tags=["phone-farm"])


@router.post("/batches", status_code=201)
async def create_batch(request: FarmBatchCreate):
    try:
        return await farm_batch_service.create(request.model_dump())
    except FarmError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


@router.get("/batches/current")
async def current_batch():
    return {
        "batch": farm_batch_service.view(farm_batch_service.repo.current()),
        "server_concurrency_limit": farm_batch_service.server_concurrency_limit(),
    }


@router.get("/batches/{batch_id}")
async def get_batch(batch_id: str):
    batch = farm_batch_service.repo.get(batch_id)
    if batch is None:
        raise HTTPException(404, "Batch not found")
    return farm_batch_service.view(batch)


@router.post("/batches/{batch_id}/stop")
async def stop_batch(batch_id: str):
    try:
        return await farm_batch_service.stop_batch(batch_id)
    except FarmError as exc:
        raise HTTPException(exc.status, exc.detail) from exc

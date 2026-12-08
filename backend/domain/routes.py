from fastapi import APIRouter

from domain import batch_routes, inventory_routes, repair_routes

router = APIRouter()
router.include_router(inventory_routes.router)
router.include_router(repair_routes.router)
router.include_router(batch_routes.router)

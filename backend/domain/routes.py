from fastapi import APIRouter
from domain import inventory_routes, repair_routes

router = APIRouter()
router.include_router(inventory_routes.router)
router.include_router(repair_routes.router)

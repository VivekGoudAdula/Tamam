"""Manager-only Hotel Setup API routes (tenant-scoped and audited)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status

from app.dependencies import ensure_not_support_view, get_user_tenant_db, require_role
from app.hotel_setup_service import (
    adjust_inventory_item,
    commit_inventory_csv,
    commit_rooms_csv,
    create_hotel_info,
    create_inventory_item,
    create_restaurant,
    create_room,
    create_room_type,
    create_rooms_range,
    delete_hotel_info,
    delete_room,
    delete_room_type,
    delete_room_type_photo,
    get_approval_rules,
    get_departments_config,
    get_hotel_profile,
    get_setup_checklist,
    list_hotel_info,
    list_inventory,
    list_restaurant_slots,
    list_restaurants,
    list_room_types,
    list_rooms,
    preview_inventory_csv,
    preview_rooms_csv,
    restock_inventory_item,
    update_approval_rules,
    update_departments_config,
    update_hotel_info,
    update_hotel_profile,
    update_inventory_item,
    update_restaurant,
    update_room,
    update_room_type,
    update_slot,
    upload_room_type_photo,
)
from app.schemas import (
    ApprovalRulesUpdateRequest,
    CsvImportCommitRequest,
    DepartmentsSlaUpdateRequest,
    HotelInfoRequest,
    HotelProfileUpdateRequest,
    InventoryAdjustRequest,
    InventoryCreateRequest,
    InventoryRestockRequest,
    InventoryUpdateRequest,
    RestaurantRequest,
    RoomCreateRequest,
    RoomRangeCreateRequest,
    RoomTypeRequest,
    RoomUpdateRequest,
    SlotUpdateRequest,
    UserOut,
)

router = APIRouter(prefix="/manager/hotel-setup", tags=["hotel-setup"])

ManagerUser = Annotated[UserOut, Depends(require_role("manager"))]


@router.get("/checklist")
async def setup_checklist(current_user: ManagerUser) -> dict[str, Any]:
    """Return setup checklist progress for the manager's hotel."""
    db = get_user_tenant_db(current_user)
    return await get_setup_checklist(db, db.hotel_id)


@router.get("/profile")
async def read_profile(current_user: ManagerUser) -> dict[str, Any]:
    """Return hotel profile and emergency numbers."""
    db = get_user_tenant_db(current_user)
    return await get_hotel_profile(db, db.hotel_id)


@router.put("/profile")
async def save_profile(
    payload: HotelProfileUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Update hotel profile and emergency numbers."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    return await update_hotel_profile(
        db, db.hotel_id, payload.model_dump(), actor_id=current_user.id
    )


# ── Room Types & Photos ──────────────────────────────────────────────────────


@router.get("/room-types")
async def get_room_types(current_user: ManagerUser) -> list[dict[str, Any]]:
    return await list_room_types(get_user_tenant_db(current_user))


@router.post("/room-types", status_code=status.HTTP_201_CREATED)
async def add_room_type(payload: RoomTypeRequest, current_user: ManagerUser) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await create_room_type(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.put("/room-types/{room_type_id}")
async def edit_room_type(
    room_type_id: str, payload: RoomTypeRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_room_type(
        get_user_tenant_db(current_user),
        room_type_id,
        payload.model_dump(),
        actor_id=current_user.id,
    )


@router.delete("/room-types/{room_type_id}")
async def remove_room_type(room_type_id: str, current_user: ManagerUser) -> dict[str, bool]:
    ensure_not_support_view(current_user)
    await delete_room_type(get_user_tenant_db(current_user), room_type_id, actor_id=current_user.id)
    return {"ok": True}


@router.post("/room-types/{room_type_id}/photos")
async def add_room_type_photo(
    room_type_id: str,
    current_user: ManagerUser,
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    raw = await file.read()
    return await upload_room_type_photo(
        get_user_tenant_db(current_user),
        room_type_id,
        file.filename or "photo.webp",
        raw,
        actor_id=current_user.id,
    )


@router.get("/room-types/{room_type_id}/photos/{photo_id}")
async def fetch_room_type_photo(
    room_type_id: str, photo_id: str, current_user: ManagerUser
) -> Response:
    db = get_user_tenant_db(current_user)
    result = await db.gridfs_bucket("room_photos").download_bytes(photo_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")
    data, content_type = result
    return Response(content=data, media_type=content_type)


@router.delete("/room-types/{room_type_id}/photos/{photo_id}")
async def remove_room_type_photo(
    room_type_id: str, photo_id: str, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await delete_room_type_photo(
        get_user_tenant_db(current_user), room_type_id, photo_id, actor_id=current_user.id
    )


# ── Rooms & CSV Import ───────────────────────────────────────────────────────


@router.get("/rooms")
async def get_rooms(current_user: ManagerUser) -> list[dict[str, Any]]:
    return await list_rooms(get_user_tenant_db(current_user))


@router.post("/rooms", status_code=status.HTTP_201_CREATED)
async def add_room(payload: RoomCreateRequest, current_user: ManagerUser) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await create_room(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.post("/rooms/range", status_code=status.HTTP_201_CREATED)
async def add_rooms_range(
    payload: RoomRangeCreateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await create_rooms_range(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.put("/rooms/{room_id}")
async def edit_room(
    room_id: str, payload: RoomUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_room(
        get_user_tenant_db(current_user),
        room_id,
        payload.model_dump(exclude_unset=True),
        actor_id=current_user.id,
    )


@router.delete("/rooms/{room_id}")
async def remove_room(room_id: str, current_user: ManagerUser) -> dict[str, bool]:
    ensure_not_support_view(current_user)
    await delete_room(get_user_tenant_db(current_user), room_id, actor_id=current_user.id)
    return {"ok": True}


@router.post("/rooms/import/preview")
async def preview_rooms_import(
    current_user: ManagerUser, file: Annotated[UploadFile, File()]
) -> dict[str, Any]:
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    return await preview_rooms_csv(get_user_tenant_db(current_user), raw)


@router.post("/rooms/import/commit")
async def commit_rooms_import(
    payload: CsvImportCommitRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await commit_rooms_csv(
        get_user_tenant_db(current_user), payload.rows, actor_id=current_user.id
    )


# ── Restaurants & Slots ──────────────────────────────────────────────────────


@router.get("/restaurants")
async def get_restaurants(current_user: ManagerUser) -> list[dict[str, Any]]:
    return await list_restaurants(get_user_tenant_db(current_user))


@router.post("/restaurants", status_code=status.HTTP_201_CREATED)
async def add_restaurant(payload: RestaurantRequest, current_user: ManagerUser) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await create_restaurant(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.put("/restaurants/{restaurant_id}")
async def edit_restaurant(
    restaurant_id: str, payload: RestaurantRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_restaurant(
        get_user_tenant_db(current_user),
        restaurant_id,
        payload.model_dump(),
        actor_id=current_user.id,
    )


@router.get("/restaurants/{restaurant_id}/slots")
async def get_restaurant_slots(
    restaurant_id: str,
    current_user: ManagerUser,
    date: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return await list_restaurant_slots(
        get_user_tenant_db(current_user), restaurant_id, date_str=date
    )


@router.patch("/slots/{slot_id}")
async def patch_slot(
    slot_id: str, payload: SlotUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_slot(
        get_user_tenant_db(current_user),
        slot_id,
        payload.model_dump(exclude_none=True),
        actor_id=current_user.id,
    )


# ── Inventory & CSV Import ───────────────────────────────────────────────────


@router.get("/inventory")
async def get_inventory(current_user: ManagerUser) -> list[dict[str, Any]]:
    return await list_inventory(get_user_tenant_db(current_user))


@router.post("/inventory", status_code=status.HTTP_201_CREATED)
async def add_inventory_item(
    payload: InventoryCreateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await create_inventory_item(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.put("/inventory/{item_id}")
async def edit_inventory_item(
    item_id: str, payload: InventoryUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_inventory_item(
        get_user_tenant_db(current_user),
        item_id,
        payload.model_dump(exclude_unset=True),
        actor_id=current_user.id,
    )


@router.post("/inventory/{item_id}/restock")
async def restock_item(
    item_id: str, payload: InventoryRestockRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await restock_inventory_item(
        get_user_tenant_db(current_user),
        item_id,
        payload.amount,
        payload.note,
        actor_id=current_user.id,
    )


@router.post("/inventory/{item_id}/adjust")
async def adjust_item(
    item_id: str, payload: InventoryAdjustRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await adjust_inventory_item(
        get_user_tenant_db(current_user),
        item_id,
        payload.delta,
        payload.reason,
        actor_id=current_user.id,
    )


@router.post("/inventory/import/preview")
async def preview_inventory_import(
    current_user: ManagerUser, file: Annotated[UploadFile, File()]
) -> dict[str, Any]:
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    return await preview_inventory_csv(get_user_tenant_db(current_user), raw)


@router.post("/inventory/import/commit")
async def commit_inventory_import(
    payload: CsvImportCommitRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await commit_inventory_csv(
        get_user_tenant_db(current_user), payload.rows, actor_id=current_user.id
    )


# ── Departments & SLA ────────────────────────────────────────────────────────


@router.get("/departments")
async def read_departments(current_user: ManagerUser) -> dict[str, Any]:
    return await get_departments_config(get_user_tenant_db(current_user))


@router.put("/departments")
async def save_departments(
    payload: DepartmentsSlaUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_departments_config(
        get_user_tenant_db(current_user),
        payload.model_dump()["departments"],
        actor_id=current_user.id,
    )


# ── Approval Rules ───────────────────────────────────────────────────────────


@router.get("/approval-rules")
async def read_approval_rules(current_user: ManagerUser) -> dict[str, Any]:
    return await get_approval_rules(get_user_tenant_db(current_user))


@router.put("/approval-rules")
async def save_approval_rules(
    payload: ApprovalRulesUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_approval_rules(
        get_user_tenant_db(current_user), payload.rules, actor_id=current_user.id
    )


# ── Hotel Info Base ──────────────────────────────────────────────────────────


@router.get("/info")
async def get_info_entries(current_user: ManagerUser) -> list[dict[str, Any]]:
    return await list_hotel_info(get_user_tenant_db(current_user))


@router.post("/info", status_code=status.HTTP_201_CREATED)
async def add_info_entry(payload: HotelInfoRequest, current_user: ManagerUser) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await create_hotel_info(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.put("/info/{entry_id}")
async def edit_info_entry(
    entry_id: str, payload: HotelInfoRequest, current_user: ManagerUser
) -> dict[str, Any]:
    ensure_not_support_view(current_user)
    return await update_hotel_info(
        get_user_tenant_db(current_user), entry_id, payload.model_dump(), actor_id=current_user.id
    )


@router.delete("/info/{entry_id}")
async def remove_info_entry(entry_id: str, current_user: ManagerUser) -> dict[str, bool]:
    ensure_not_support_view(current_user)
    await delete_hotel_info(get_user_tenant_db(current_user), entry_id, actor_id=current_user.id)
    return {"ok": True}

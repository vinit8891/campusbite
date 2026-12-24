"""Routes for Multi-Tier Partner Onboarding, KYC Document Uploads, and Admin Verification Decisions."""

from __future__ import annotations

from datetime import UTC, datetime
import os
import shutil
import uuid
from typing import Annotated, Any, Optional
from bson import ObjectId

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse

from app.auth.auth import require_roles
from app.auth.roles import ADMIN, DELIVERY_PARTNER, RESTAURANT_OWNER
from app.auth.security import hash_password
from app.core.logging import get_logger
from app.core.rate_limiter import limiter
from app.core.sanitize import sanitize_email
from app.db.database import database
from app.schemas.partner_onboarding import (
    CourierOnboardingRequest,
    CourierType,
    RestaurantOnboardingRequest,
    VendorType,
    VerificationDecisionRequest,
    VerificationStatus,
)

logger = get_logger(__name__)

router = APIRouter(
    tags=["Partner Onboarding & Verification"],
)

UPLOAD_DIR = os.path.join(os.getcwd(), "uploads", "kyc")
os.makedirs(UPLOAD_DIR, exist_ok=True)


# ==============================================================================
# 1. Restaurant / Vendor Multi-Tier Onboarding
# ==============================================================================

@router.post("/restaurant/onboard")
async def onboard_restaurant(
    payload: RestaurantOnboardingRequest,
):
    """
    Onboards a new canteen, home tiffin kitchen, or food stall partner.
    Stores KYC and banking details in PENDING_VERIFICATION state.
    """
    logger.info("partner_onboarding.restaurant request received vendor_type=%s", payload.vendor_type)

    email = sanitize_email(payload.email)
    phone = payload.phone.strip()

    # Check if restaurant or restaurant owner exists
    existing_owner = await database["restaurant_owners"].find_one(
        {"$or": [{"email": email}, {"phone": phone}]}
    )
    if existing_owner:
        raise HTTPException(
            status_code=400,
            detail="An account with this email or phone number is already registered.",
        )

    existing_restaurant = await database["restaurants"].find_one(
        {"$or": [{"email": email}, {"phone": phone}]}
    )
    if existing_restaurant:
        raise HTTPException(
            status_code=400,
            detail="A restaurant or food stall with this email or phone is already registered.",
        )

    hashed_pwd = hash_password(payload.password)
    now = datetime.now(UTC)

    address_val = (
        payload.address
        or payload.stall_location
        or payload.address_or_stall_landmark
        or ""
    )

    restaurant_doc = {
        "name": payload.business_name,
        "business_name": payload.business_name,
        "owner_name": payload.owner_name,
        "email": email,
        "phone": phone,
        "password": hashed_pwd,
        "vendor_type": payload.vendor_type.value,
        "address": address_val,
        "stall_location": payload.stall_location or address_val,
        "address_or_stall_landmark": address_val,
        "latitude": payload.latitude,
        "longitude": payload.longitude,
        "is_inside_campus": payload.is_inside_campus,
        "compliance_doc_type": payload.compliance_doc_type.value,
        "compliance_doc_url": payload.compliance_doc_url,
        "kitchen_or_stall_photo_url": payload.kitchen_or_stall_photo_url,
        "bank_account_holder": payload.bank_account_holder,
        "bank_account_number": payload.bank_account_number,
        "bank_ifsc_code": payload.bank_ifsc_code,
        "settlement_upi_id": payload.settlement_upi_id,
        "is_verified": False,
        "verification_status": "pending",
        "is_active": False,
        "is_open": False,
        "created_at": now,
        "updated_at": now,
    }

    res = await database["restaurants"].insert_one(restaurant_doc)
    restaurant_id = str(res.inserted_id)

    # Sync into restaurant_owners collection for dashboard auth
    owner_doc = {
        "restaurant_id": restaurant_id,
        "owner_name": payload.owner_name,
        "email": email,
        "phone": phone,
        "password": hashed_pwd,
        "restaurant_name": payload.business_name,
        "vendor_type": payload.vendor_type.value,
        "is_verified": False,
        "verification_status": "pending",
        "is_active": False,
        "created_at": now,
    }
    await database["restaurant_owners"].insert_one(owner_doc)

    logger.info("partner_onboarding.restaurant registered id=%s", restaurant_id)
    return {
        "success": True,
        "message": "Restaurant onboarding application submitted successfully. Verification pending approval.",
        "id": restaurant_id,
        "verification_status": VerificationStatus.PENDING_VERIFICATION.value,
    }


# ==============================================================================
# 2. Courier / Runner Multi-Tier Onboarding
# ==============================================================================

@router.post("/delivery/onboard")
@router.post("/api/partner/courier")
async def onboard_courier(
    payload: CourierOnboardingRequest,
):
    """
    Onboards a new Student Runner or External Gig Courier partner.
    Stores identification and payout details in PENDING_VERIFICATION state.
    """
    logger.info("partner_onboarding.courier request received courier_type=%s", payload.courier_type)

    email = sanitize_email(payload.email)
    phone = payload.phone.strip()

    existing_courier = await database["delivery_partners"].find_one(
        {"$or": [{"email": email}, {"phone": phone}]}
    )
    if existing_courier:
        raise HTTPException(
            status_code=400,
            detail="A courier with this email or phone number is already registered.",
        )

    hashed_pwd = hash_password(payload.password)
    now = datetime.now(UTC)

    courier_address = (
        payload.address
        or payload.residence_address
        or payload.hostel_block
        or (payload.student_details.address if payload.student_details else None)
        or (payload.student_details.residence_address if payload.student_details else None)
        or (payload.student_details.hostel_block if payload.student_details else None)
        or ""
    )
    courier_lat = payload.latitude or (payload.student_details.latitude if payload.student_details else None)
    courier_lng = payload.longitude or (payload.student_details.longitude if payload.student_details else None)

    courier_doc = {
        "name": payload.full_name,
        "full_name": payload.full_name,
        "email": email,
        "phone": phone,
        "password": hashed_pwd,
        "courier_type": payload.courier_type.value,
        "transit_mode": payload.transit_mode.value,
        "vehicle_type": payload.transit_mode.value,
        "vehicle": payload.transit_mode.value,
        "vehicle_number": payload.vehicle_number or "",
        "id_proof_type": payload.id_proof_type.value,
        "id_proof_doc_url": payload.id_proof_doc_url,
        "student_details": payload.student_details.model_dump() if payload.student_details else None,
        "address": courier_address,
        "residence_address": courier_address,
        "hostel_block": courier_address,
        "latitude": courier_lat,
        "longitude": courier_lng,
        "payout_upi_id": payload.payout_upi_id,
        "emergency_contact_phone": payload.emergency_contact_phone,
        "is_verified": False,
        "verification_status": "pending",
        "is_active": False,
        "is_on_duty": False,
        "is_online": False,
        "online": False,
        "cash_in_hand": 0.0,
        "total_payout_earned": 0.0,
        "net_cash_due": 0.0,
        "created_at": now,
        "updated_at": now,
    }

    res = await database["delivery_partners"].insert_one(courier_doc)
    courier_id = str(res.inserted_id)

    logger.info("partner_onboarding.courier registered id=%s", courier_id)
    return {
        "success": True,
        "message": "Courier onboarding application submitted successfully. Verification pending approval.",
        "id": courier_id,
        "verification_status": VerificationStatus.PENDING_VERIFICATION.value,
    }


# ==============================================================================
# 3. Secure KYC & Compliance Document Upload
# ==============================================================================

ALLOWED_KYC_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
ALLOWED_KYC_MIMES = {"image/jpeg", "image/png", "application/pdf"}
MAX_KYC_FILE_BYTES = 5 * 1024 * 1024  # 5 MB


def _matches_magic_bytes(header: bytes, mime: str) -> bool:
    if mime == "application/pdf":
        return header.startswith(b"%PDF-")
    if mime == "image/png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/jpeg":
        return header.startswith(b"\xff\xd8\xff")
    return False


@router.post("/api/upload/kyc-document")
@limiter.limit("10/minute")
async def upload_kyc_document(
    request: Request,
    file: UploadFile = File(...),
):
    """
    Accepts image (JPEG, PNG) or PDF documents for partner KYC, FSSAI,
    Student ID, and Kitchen photos.
    Note: Public pre-signup onboarding endpoint protected by strict MIME,
    extension, magic-byte, size (5 MB), UUID filename, and rate-limit checks.
    Files are NOT served statically; retrieval requires authenticated download.
    """
    logger.info("partner_onboarding.upload_doc received filename=%s content_type=%s", file.filename, file.content_type)

    if not file.filename:
        raise HTTPException(status_code=400, detail="No file submitted.")

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_KYC_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file format. Please upload JPG, PNG, or PDF documents.",
        )

    content_type = (file.content_type or "").lower().strip()
    if content_type not in ALLOWED_KYC_MIMES:
        raise HTTPException(
            status_code=400,
            detail="Unsupported MIME type. Only image/jpeg, image/png, and application/pdf are allowed.",
        )

    content = await file.read(MAX_KYC_FILE_BYTES + 1)
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > MAX_KYC_FILE_BYTES:
        raise HTTPException(status_code=413, detail="File too large. Maximum allowed size is 5 MB.")

    if not _matches_magic_bytes(content[:16], content_type):
        raise HTTPException(
            status_code=400,
            detail="File contents do not match the declared file type.",
        )

    generated_filename = f"{uuid.uuid4().hex}{ext}"
    dest_path = os.path.realpath(os.path.join(UPLOAD_DIR, generated_filename))
    real_upload_dir = os.path.realpath(UPLOAD_DIR)
    if os.path.commonpath([real_upload_dir, dest_path]) != real_upload_dir:
        raise HTTPException(status_code=400, detail="Invalid upload destination.")

    try:
        with open(dest_path, "wb") as buffer:
            buffer.write(content)
    except Exception as exc:
        logger.error("Failed to save KYC file error=%s", exc)
        raise HTTPException(status_code=500, detail="Failed to save uploaded document.") from exc

    file_url = f"/api/uploads/kyc/{generated_filename}"
    return {
        "success": True,
        "file_url": file_url,
        "filename": generated_filename,
    }


@router.get("/api/uploads/kyc/{filename}")
async def download_kyc_document(
    filename: str,
    current_user: Annotated[
        dict, Depends(require_roles(ADMIN, RESTAURANT_OWNER, DELIVERY_PARTNER))
    ],
):
    """
    Authenticated KYC document retrieval endpoint (replaces public static /uploads mount).
    Admin can view any KYC document; partners/runners can only access files linked to their own record.
    """
    safe_name = os.path.basename((filename or "").strip())
    if not safe_name or safe_name != filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    ext = os.path.splitext(safe_name)[1].lower()
    if ext not in ALLOWED_KYC_EXTENSIONS:
        raise HTTPException(status_code=404, detail="Document not found.")

    real_upload_dir = os.path.realpath(UPLOAD_DIR)
    file_path = os.path.realpath(os.path.join(real_upload_dir, safe_name))
    if os.path.commonpath([real_upload_dir, file_path]) != real_upload_dir:
        raise HTTPException(status_code=400, detail="Invalid file path.")

    if current_user.get("role") != ADMIN:
        user_email = str(current_user.get("email") or current_user.get("sub") or "").strip().lower()
        user_phone = str(current_user.get("phone") or "").strip()
        target_url = f"/api/uploads/kyc/{safe_name}"
        legacy_url = f"/uploads/kyc/{safe_name}"
        url_match = {"$in": [target_url, legacy_url]}

        owns_doc = False
        if current_user.get("role") == RESTAURANT_OWNER and user_email:
            owner_doc = await database["restaurants"].find_one({
                "email": user_email,
                "$or": [
                    {"compliance_doc_url": url_match},
                    {"kitchen_or_stall_photo_url": url_match},
                ],
            })
            owns_doc = owner_doc is not None
        elif current_user.get("role") == DELIVERY_PARTNER:
            id_clauses: list[dict[str, Any]] = []
            if user_email:
                id_clauses.append({"email": user_email})
            if user_phone:
                id_clauses.append({"phone": user_phone})
            if id_clauses:
                runner_doc = await database["delivery_partners"].find_one({
                    "$and": [
                        {"$or": id_clauses},
                        {"id_proof_doc_url": url_match},
                    ]
                })
                owns_doc = runner_doc is not None

        if not owns_doc:
            raise HTTPException(status_code=403, detail="Insufficient permissions to access this KYC document.")

    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Document not found.")

    media_map = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".pdf": "application/pdf",
    }
    return FileResponse(
        path=file_path,
        media_type=media_map.get(ext, "application/octet-stream"),
        filename=safe_name,
    )


# ==============================================================================
# 4. Admin Verification Queue & Decision Endpoints
# ==============================================================================

async def _iterate_cursor(cursor):
    if hasattr(cursor, "__aiter__"):
        async for doc in cursor:
            yield doc
    elif hasattr(cursor, "__iter__"):
        for doc in cursor:
            yield doc


@router.get("/admin/verifications/pending")
async def get_pending_verifications(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    partner_type: Annotated[str | None, Query()] = "all",
    tab: Annotated[str | None, Query()] = None,
):
    """
    Returns pending partner applications across Canteens, Tiffin Dabbas, Stalls,
    Student Couriers, and External Couriers for Admin review.
    Returns category arrays and an explicit counts dictionary.
    """
    pt = (tab or partner_type or "all").lower().strip()

    restaurant_query: dict[str, Any] = {
        "$or": [
            {"verification_status": {"$in": ["PENDING_VERIFICATION", "pending"]}},
            {"verification_status": {"$exists": False}},
        ]
    }
    courier_query: dict[str, Any] = {
        "$or": [
            {"verification_status": {"$in": ["PENDING_VERIFICATION", "pending"]}},
            {"verification_status": {"$exists": False}},
        ]
    }

    canteens = []
    tiffins = []
    stalls = []

    restaurant_cursor = database["restaurants"].find(restaurant_query).sort("created_at", -1)
    async for doc in _iterate_cursor(restaurant_cursor):
        v_type = doc.get("vendor_type") or "CAMPUS_CANTEEN"
        item = {
            "id": str(doc["_id"]),
            "partner_type": "restaurant",
            "partner_category": "RESTAURANT",
            "vendor_type": v_type,
            "courier_type": None,
            "business_name": doc.get("business_name") or doc.get("name") or "Unnamed Kitchen",
            "owner_name": doc.get("owner_name") or doc.get("name") or "Partner",
            "applicant_name": doc.get("owner_name") or doc.get("name") or "Partner",
            "email": doc.get("email") or "",
            "phone": doc.get("phone") or "",
            "address": doc.get("address") or doc.get("address_or_stall_landmark") or doc.get("stall_location") or "",
            "address_or_stall_landmark": doc.get("address_or_stall_landmark") or doc.get("address") or "",
            "stall_location": doc.get("stall_location") or doc.get("address") or "",
            "latitude": doc.get("latitude"),
            "longitude": doc.get("longitude"),
            "is_inside_campus": doc.get("is_inside_campus", True),
            "compliance_doc_type": doc.get("compliance_doc_type") or "COLLEGE_PERMIT",
            "compliance_doc_url": doc.get("compliance_doc_url") or "",
            "kitchen_or_stall_photo_url": doc.get("kitchen_or_stall_photo_url") or "",
            "id_proof_type": None,
            "id_proof_doc_url": None,
            "student_details": None,
            "transit_mode": None,
            "vehicle_number": None,
            "bank_account_holder": doc.get("bank_account_holder") or "",
            "bank_account_number": doc.get("bank_account_number") or "",
            "bank_ifsc_code": doc.get("bank_ifsc_code") or "",
            "settlement_upi_id": doc.get("settlement_upi_id") or "",
            "bank_details": {
                "account_holder": doc.get("bank_account_holder") or "",
                "account_number": doc.get("bank_account_number") or "",
                "ifsc": doc.get("bank_ifsc_code") or "",
            },
            "upi_id": doc.get("settlement_upi_id") or "",
            "emergency_contact_phone": None,
            "verification_status": doc.get("verification_status") or "PENDING_VERIFICATION",
            "rejection_reason": doc.get("rejection_reason"),
            "created_at": doc.get("created_at").isoformat() if hasattr(doc.get("created_at"), "isoformat") else str(doc.get("created_at") or ""),
        }
        if v_type == VendorType.CAMPUS_CANTEEN.value:
            canteens.append(item)
        elif v_type == VendorType.HOME_TIFFIN.value:
            tiffins.append(item)
        elif v_type == VendorType.STREET_STALL.value:
            stalls.append(item)
        else:
            canteens.append(item)

    students = []
    externals = []

    courier_cursor = database["delivery_partners"].find(courier_query).sort("created_at", -1)
    async for doc in _iterate_cursor(courier_cursor):
        c_type = doc.get("courier_type") or ("STUDENT" if doc.get("student_details") else "EXTERNAL_GIG")
        item = {
            "id": str(doc["_id"]),
            "partner_type": "courier",
            "partner_category": "COURIER",
            "vendor_type": None,
            "courier_type": c_type,
            "business_name": None,
            "full_name": doc.get("full_name") or doc.get("name") or "Courier Runner",
            "applicant_name": doc.get("full_name") or doc.get("name") or "Courier Runner",
            "email": doc.get("email") or "",
            "phone": doc.get("phone") or "",
            "address": doc.get("address") or doc.get("residence_address") or doc.get("hostel_block") or (doc.get("student_details", {}).get("hostel_block") if isinstance(doc.get("student_details"), dict) else "") or "",
            "residence_address": doc.get("residence_address") or doc.get("address") or "",
            "hostel_block": doc.get("hostel_block") or (doc.get("student_details", {}).get("hostel_block") if isinstance(doc.get("student_details"), dict) else "") or "",
            "latitude": doc.get("latitude") or (doc.get("student_details", {}).get("latitude") if isinstance(doc.get("student_details"), dict) else None),
            "longitude": doc.get("longitude") or (doc.get("student_details", {}).get("longitude") if isinstance(doc.get("student_details"), dict) else None),
            "is_inside_campus": True,
            "compliance_doc_type": None,
            "compliance_doc_url": None,
            "kitchen_or_stall_photo_url": None,
            "id_proof_type": doc.get("id_proof_type") or "STUDENT_ID",
            "id_proof_doc_url": doc.get("id_proof_doc_url") or "",
            "student_details": doc.get("student_details"),
            "transit_mode": doc.get("transit_mode") or doc.get("vehicle_type") or "BICYCLE",
            "vehicle_number": doc.get("vehicle_number") or "",
            "bank_details": None,
            "payout_upi_id": doc.get("payout_upi_id") or "",
            "upi_id": doc.get("payout_upi_id") or "",
            "emergency_contact_phone": doc.get("emergency_contact_phone") or "",
            "verification_status": doc.get("verification_status") or "PENDING_VERIFICATION",
            "rejection_reason": doc.get("rejection_reason"),
            "created_at": doc.get("created_at").isoformat() if hasattr(doc.get("created_at"), "isoformat") else str(doc.get("created_at") or ""),
        }
        if c_type == CourierType.STUDENT.value:
            students.append(item)
        else:
            externals.append(item)

    counts = {
        "all": len(canteens) + len(tiffins) + len(stalls) + len(students) + len(externals),
        "canteens": len(canteens),
        "tiffins": len(tiffins),
        "stalls": len(stalls),
        "students": len(students),
        "externals": len(externals),
    }

    if pt == "canteens":
        filtered_items = canteens
    elif pt == "tiffins":
        filtered_items = tiffins
    elif pt == "stalls":
        filtered_items = stalls
    elif pt in ("students",):
        filtered_items = students
    elif pt in ("externals", "riders"):
        filtered_items = externals
    elif pt in ("restaurants", "vendor"):
        filtered_items = canteens + tiffins + stalls
    elif pt in ("couriers", "delivery"):
        filtered_items = students + externals
    else:
        filtered_items = canteens + tiffins + stalls + students + externals

    return {
        "success": True,
        "total": len(filtered_items),
        "canteens": canteens,
        "tiffins": tiffins,
        "stalls": stalls,
        "students": students,
        "externals": externals,
        "counts": counts,
        "items": filtered_items,
    }


@router.post("/admin/verifications/{partner_type}/{partner_id}/decision")
async def process_verification_decision(
    partner_type: str,
    partner_id: str,
    payload: VerificationDecisionRequest,
    _: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Approve, reject, or suspend a partner onboarding application.
    Transitioning to APPROVED unlocks menu publish / order dispatch.
    """
    norm_type = partner_type.lower().strip()
    try:
        oid = ObjectId(partner_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid partner ID format.")

    now = datetime.now(UTC)
    action = payload.action.upper()
    next_status = (
        VerificationStatus.APPROVED.value
        if action == "APPROVE"
        else (VerificationStatus.REJECTED.value if action == "REJECT" else VerificationStatus.SUSPENDED.value)
    )

    update_fields = {
        "verification_status": next_status,
        "updated_at": now,
    }
    if action == "APPROVE":
        update_fields["verification_status"] = "approved"
        update_fields["is_verified"] = True
        update_fields["is_active"] = True
        update_fields["verified_at"] = now
        update_fields["approved_at"] = now
        update_fields["rejection_reason"] = None
    elif action == "REJECT":
        update_fields["verification_status"] = "rejected"
        update_fields["is_verified"] = False
        update_fields["is_active"] = False
        update_fields["rejection_reason"] = payload.rejection_reason or "Application did not meet compliance criteria."
    elif action == "SUSPEND":
        update_fields["verification_status"] = "suspended"
        update_fields["is_verified"] = False
        update_fields["is_active"] = False
        update_fields["rejection_reason"] = payload.rejection_reason or "Account suspended by platform admin."

    if norm_type in ("restaurant", "restaurants", "vendor", "canteen", "tiffin", "stall"):
        res = await database["restaurants"].find_one_and_update(
            {"_id": oid},
            {"$set": update_fields},
            return_document=True,
        )
        if not res:
            raise HTTPException(status_code=404, detail="Restaurant applicant not found.")

        # Also update restaurant_owners collection
        await database["restaurant_owners"].update_many(
            {"$or": [{"restaurant_id": partner_id}, {"email": res.get("email")}]},
            {"$set": update_fields},
        )

        return {
            "success": True,
            "message": f"Restaurant {res.get('name', '')} {action.lower()}d successfully.",
            "partner_id": partner_id,
            "verification_status": next_status,
        }

    elif norm_type in ("courier", "couriers", "delivery", "delivery_partner", "delivery_partners", "rider"):
        res = await database["delivery_partners"].find_one_and_update(
            {"_id": oid},
            {"$set": update_fields},
            return_document=True,
        )
        if not res:
            raise HTTPException(status_code=404, detail="Courier applicant not found.")

        return {
            "success": True,
            "message": f"Courier {res.get('name', '')} {action.lower()}d successfully.",
            "partner_id": partner_id,
            "verification_status": next_status,
        }

    else:
        raise HTTPException(status_code=400, detail="Unknown partner type. Must be 'restaurant' or 'courier'.")


@router.post("/admin/verifications/{partner_id}/approve")
@router.post("/admin/verifications/{partner_type}/{partner_id}/approve")
async def approve_partner_verification(
    partner_id: str,
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    partner_type: str = "restaurant",
):
    """
    Direct approval endpoint to approve and activate partner live.
    Updates MongoDB with verification_status='approved', is_verified=True, is_active=True, verified_at=now.
    """
    try:
        oid = ObjectId(partner_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid partner ID format.")

    now = datetime.now(UTC)
    update_fields = {
        "verification_status": "approved",
        "is_verified": True,
        "is_active": True,
        "verified_at": now,
        "approved_at": now,
        "updated_at": now,
        "rejection_reason": None,
    }

    norm_type = partner_type.lower().strip()
    res = None
    if norm_type in ("restaurant", "restaurants", "vendor", "canteen", "tiffin", "stall"):
        res = await database["restaurants"].find_one_and_update(
            {"_id": oid},
            {"$set": update_fields},
            return_document=True,
        )
        if res:
            await database["restaurant_owners"].update_many(
                {"$or": [{"restaurant_id": partner_id}, {"email": res.get("email")}]},
                {"$set": update_fields},
            )

    if not res:
        res = await database["delivery_partners"].find_one_and_update(
            {"_id": oid},
            {"$set": update_fields},
            return_document=True,
        )

    if not res:
        raise HTTPException(status_code=404, detail="Partner applicant not found.")

    partner_name = res.get("name") or res.get("business_name") or res.get("full_name") or ""
    return {
        "success": True,
        "message": f"Partner {partner_name} approved and activated live successfully.",
        "partner_id": partner_id,
        "verification_status": "approved",
        "is_verified": True,
        "is_active": True,
        "verified_at": now.isoformat(),
    }

import {
  AlertTriangle,
  BedDouble,
  BookOpen,
  Building2,
  CheckCircle2,
  Circle,
  Clock,
  ImagePlus,
  Package,
  Plus,
  ShieldCheck,
  Trash2,
  Upload,
  UtensilsCrossed,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { API_URL, ApiError, apiRequest, getStoredToken } from "../../lib/api";
import { Badge, Button, Card, Input, Modal, Select, Toast } from "../ui";

type SetupSection =
  | "profile"
  | "rooms"
  | "restaurants"
  | "inventory"
  | "departments"
  | "approvals"
  | "info";

interface ChecklistItem {
  key: string;
  label: string;
  done: boolean;
  count: number;
}

interface ChecklistState {
  completed: number;
  total: number;
  items: ChecklistItem[];
}

interface HotelProfile {
  name: string;
  slug: string;
  city: string;
  country: string;
  timezone: string;
  address: string;
  phone: string;
  check_in_time: string;
  check_out_time: string;
  currency: string;
  languages: string[];
  default_reply_language: string;
  emergency_numbers: {
    ambulance: string;
    police: string;
    fire: string;
    security_desk: string;
  };
}

interface RoomTypeRow {
  id: string;
  name: string;
  description: string;
  capacity: number;
  bed_type: string;
  amenities: string[];
  nightly_rate: number;
  photos: string[];
}

interface RoomRow {
  id: string;
  number: string;
  floor: number;
  type: string;
  connecting_room?: string | null;
  status: "available" | "occupied" | "maintenance" | "inactive";
}

interface WeekdayHours {
  open: string;
  close: string;
  closed: boolean;
}

interface RestaurantRow {
  id: string;
  name: string;
  slug: string;
  cuisine: string;
  opening_hours: Record<string, WeekdayHours>;
  slot_length: number;
  seats_per_slot: number;
  max_party_size: number;
  in_room_dining: boolean;
  auto_confirm?: boolean;
  min_lead_hours?: number;
  cancel_cutoff_hours?: number;
  approval_above_party?: number;
  request_timeout_minutes?: number;
}

interface SlotRow {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  date: string;
  time: string;
  seats_total: number;
  seats_booked: number;
  blocked: boolean;
}

interface InventoryRow {
  id: string;
  sku: string;
  name: string;
  category: string;
  unit: string;
  stock: number;
  low_threshold: number;
  substitutes: string[];
}

interface PrioritySla {
  acknowledge_minutes: number;
  complete_minutes: number;
}

interface DepartmentConfig {
  sla: Record<"low" | "normal" | "high" | "urgent", PrioritySla>;
  staff_capacity: number;
}

interface ApprovalRuleRow {
  key: string;
  description: string;
  enabled: boolean;
}

interface HotelInfoRow {
  id: string;
  title: string;
  text: string;
  language: string;
  public?: boolean;
}

interface CsvPreviewResult {
  total_rows: number;
  valid_rows: Record<string, unknown>[];
  errors: { row: number; error: string; data: Record<string, unknown> }[];
}

const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const PRIORITIES = ["low", "normal", "high", "urgent"] as const;

function defaultOpeningHours(): Record<string, WeekdayHours> {
  return Object.fromEntries(
    WEEKDAYS.map((d) => [d, { open: "07:00", close: "23:00", closed: false }]),
  );
}

/**
 * Authenticated WebP image preview for GridFS room-type photos.
 */
function RoomPhotoThumb({
  roomTypeId,
  photoId,
  onDelete,
}: {
  roomTypeId: string;
  photoId: string;
  onDelete: () => void;
}) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    const token = getStoredToken();
    fetch(`${API_URL}/manager/hotel-setup/room-types/${roomTypeId}/photos/${photoId}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!active || !blob) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      })
      .catch(() => undefined);

    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [roomTypeId, photoId]);

  return (
    <div className="group relative h-16 w-20 overflow-hidden rounded-lg border border-line bg-sand">
      {src ? (
        <img src={src} alt="Room type" className="h-full w-full object-cover" />
      ) : (
        <div className="flex h-full w-full items-center justify-center text-[10px] text-muted">
          WebP
        </div>
      )}
      <button
        type="button"
        onClick={onDelete}
        title="Remove photo"
        className="absolute right-1 top-1 hidden rounded bg-navy-950/80 p-1 text-ivory group-hover:block"
      >
        <Trash2 className="h-3 w-3" />
      </button>
    </div>
  );
}

/**
 * Manager Hotel Setup workspace with completion checklist and all configuration sections.
 */
export function HotelSetupTab({ onOpenTeamTab }: { onOpenTeamTab: () => void }) {
  const [section, setSection] = useState<SetupSection>("profile");
  const [checklist, setChecklist] = useState<ChecklistState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [submittingModal, setSubmittingModal] = useState(false);

  // Profile
  const [profile, setProfile] = useState<HotelProfile | null>(null);
  const [langInput, setLangInput] = useState("en, ar, hi, ru");
  const [savingProfile, setSavingProfile] = useState(false);

  // Room types & rooms
  const [roomTypes, setRoomTypes] = useState<RoomTypeRow[]>([]);
  const [rooms, setRooms] = useState<RoomRow[]>([]);
  const [rtFormOpen, setRtFormOpen] = useState(false);
  const [editingRt, setEditingRt] = useState<RoomTypeRow | null>(null);
  const [rtName, setRtName] = useState("");
  const [rtDesc, setRtDesc] = useState("");
  const [rtCap, setRtCap] = useState("2");
  const [rtBed, setRtBed] = useState("King");
  const [rtAmenities, setRtAmenities] = useState("Wi-Fi, AC, Smart TV");
  const [rtRate, setRtRate] = useState("450");

  const [roomFormOpen, setRoomFormOpen] = useState(false);
  const [editingRoom, setEditingRoom] = useState<RoomRow | null>(null);
  const [roomNumber, setRoomNumber] = useState("");
  const [roomFloor, setRoomFloor] = useState("1");
  const [roomTypeSel, setRoomTypeSel] = useState("");
  const [roomConnecting, setRoomConnecting] = useState("");
  const [roomStatus, setRoomStatus] = useState<RoomRow["status"]>("available");

  const [rangeOpen, setRangeOpen] = useState(false);
  const [rangeStart, setRangeStart] = useState("1");
  const [rangeEnd, setRangeEnd] = useState("3");
  const [rangePerFloor, setRangePerFloor] = useState("10");
  const [rangeType, setRangeType] = useState("");

  // Restaurants & slots
  const [restaurants, setRestaurants] = useState<RestaurantRow[]>([]);
  const [restOpen, setRestOpen] = useState(false);
  const [editingRest, setEditingRest] = useState<RestaurantRow | null>(null);
  const [restName, setRestName] = useState("");
  const [restCuisine, setRestCuisine] = useState("");
  const [restSlotLen, setRestSlotLen] = useState("60");
  const [restSeats, setRestSeats] = useState("24");
  const [restParty, setRestParty] = useState("8");
  const [restInRoom, setRestInRoom] = useState(false);
  const [restAutoConfirm, setRestAutoConfirm] = useState(true);
  const [restMinLead, setRestMinLead] = useState("2");
  const [restCancelCutoff, setRestCancelCutoff] = useState("2");
  const [restApprovalAbove, setRestApprovalAbove] = useState("8");
  const [restReqTimeout, setRestReqTimeout] = useState("60");
  const [restHours, setRestHours] = useState<Record<string, WeekdayHours>>(defaultOpeningHours);
  const [selectedRestId, setSelectedRestId] = useState<string | null>(null);
  const [slots, setSlots] = useState<SlotRow[]>([]);
  const [slotDateFilter, setSlotDateFilter] = useState("");

  // Inventory
  const [inventory, setInventory] = useState<InventoryRow[]>([]);
  const [invOpen, setInvOpen] = useState(false);
  const [editingInv, setEditingInv] = useState<InventoryRow | null>(null);
  const [invName, setInvName] = useState("");
  const [invCategory, setInvCategory] = useState("linens");
  const [invUnit, setInvUnit] = useState("pcs");
  const [invStock, setInvStock] = useState("50");
  const [invThresh, setInvThresh] = useState("10");
  const [invSubs, setInvSubs] = useState("");
  const [restockTarget, setRestockTarget] = useState<InventoryRow | null>(null);
  const [restockAmt, setRestockAmt] = useState("20");
  const [adjustTarget, setAdjustTarget] = useState<InventoryRow | null>(null);
  const [adjustDelta, setAdjustDelta] = useState("-5");
  const [adjustReason, setAdjustReason] = useState("");

  // Departments & SLA
  const [departments, setDepartments] = useState<Record<string, DepartmentConfig>>({});
  const [savingDepts, setSavingDepts] = useState(false);

  // Approval rules
  const [approvalRules, setApprovalRules] = useState<ApprovalRuleRow[]>([]);
  const [savingRules, setSavingRules] = useState(false);

  // Hotel info base
  const [infoEntries, setInfoEntries] = useState<HotelInfoRow[]>([]);
  const [infoOpen, setInfoOpen] = useState(false);
  const [editingInfo, setEditingInfo] = useState<HotelInfoRow | null>(null);
  const [infoTitle, setInfoTitle] = useState("");
  const [infoText, setInfoText] = useState("");
  const [infoLang, setInfoLang] = useState("en");
  const [infoPublic, setInfoPublic] = useState(true);

  // CSV Import modal
  const [csvTarget, setCsvTarget] = useState<"rooms" | "inventory" | null>(null);
  const [csvPreview, setCsvPreview] = useState<CsvPreviewResult | null>(null);
  const [csvBusy, setCsvBusy] = useState(false);

  const notify = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(null), 3500);
  };

  const loadChecklist = useCallback(async () => {
    const res = await apiRequest<ChecklistState>("/manager/hotel-setup/checklist");
    setChecklist(res);
  }, []);

  const loadSectionData = useCallback(async () => {
    setError(null);
    try {
      await loadChecklist();
      const [prof, rts, rms, rests, inv, depts, rules, infos] = await Promise.all([
        apiRequest<HotelProfile>("/manager/hotel-setup/profile"),
        apiRequest<RoomTypeRow[]>("/manager/hotel-setup/room-types"),
        apiRequest<RoomRow[]>("/manager/hotel-setup/rooms"),
        apiRequest<RestaurantRow[]>("/manager/hotel-setup/restaurants"),
        apiRequest<InventoryRow[]>("/manager/hotel-setup/inventory"),
        apiRequest<{ departments: Record<string, DepartmentConfig> }>("/manager/hotel-setup/departments"),
        apiRequest<{ rules: ApprovalRuleRow[] }>("/manager/hotel-setup/approval-rules"),
        apiRequest<HotelInfoRow[]>("/manager/hotel-setup/info"),
      ]);
      setProfile(prof);
      setLangInput(prof.languages.join(", "));
      setRoomTypes(rts);
      setRooms(rms);
      setRestaurants(rests);
      setInventory(inv);
      setDepartments(depts.departments);
      setApprovalRules(rules.rules);
      setInfoEntries(infos);
      if (rts.length > 0 && !roomTypeSel) setRoomTypeSel(rts[0].name);
      if (rts.length > 0 && !rangeType) setRangeType(rts[0].name);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load hotel setup");
    }
  }, [loadChecklist, rangeType, roomTypeSel]);

  useEffect(() => {
    void loadSectionData();
  }, [loadSectionData]);

  async function loadSlots(restId: string, dateStr = slotDateFilter) {
    const q = dateStr ? `?date=${encodeURIComponent(dateStr)}` : "";
    const res = await apiRequest<SlotRow[]>(
      `/manager/hotel-setup/restaurants/${restId}/slots${q}`,
    );
    setSelectedRestId(restId);
    setSlots(res);
  }

  function jumpFromChecklist(key: string) {
    if (key === "staff") {
      onOpenTeamTab();
      return;
    }
    if (key === "room_types" || key === "rooms") setSection("rooms");
    else if (key === "restaurants") setSection("restaurants");
    else if (key === "inventory") setSection("inventory");
    else if (key === "hotel_info") setSection("info");
    else setSection("profile");
  }

  // ── Handlers ───────────────────────────────────────────────────────────────

  async function handleSaveProfile(e: FormEvent) {
    e.preventDefault();
    if (!profile) return;
    setSavingProfile(true);
    setError(null);
    try {
      const langs = langInput
        .split(",")
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      const updated = await apiRequest<HotelProfile>("/manager/hotel-setup/profile", {
        method: "PUT",
        body: JSON.stringify({
          name: profile.name,
          address: profile.address,
          phone: profile.phone,
          check_in_time: profile.check_in_time,
          check_out_time: profile.check_out_time,
          currency: profile.currency,
          languages: langs.length > 0 ? langs : ["en"],
          default_reply_language: profile.default_reply_language,
          emergency_numbers: profile.emergency_numbers,
        }),
      });
      setProfile(updated);
      await loadChecklist();
      notify("Hotel profile saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save profile");
    } finally {
      setSavingProfile(false);
    }
  }

  async function handleSaveRoomType(e: FormEvent) {
    e.preventDefault();
    setSubmittingModal(true);
    setError(null);
    try {
      const payload = {
        name: rtName.trim(),
        description: rtDesc.trim(),
        capacity: Number(rtCap),
        bed_type: rtBed.trim(),
        amenities: rtAmenities
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        nightly_rate: Number(rtRate),
      };
      if (editingRt) {
        await apiRequest(`/manager/hotel-setup/room-types/${editingRt.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await apiRequest("/manager/hotel-setup/room-types", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setRtFormOpen(false);
      await loadSectionData();
      notify("Room type saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save room type");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handleUploadPhoto(roomTypeId: string, file: File) {
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      await apiRequest(`/manager/hotel-setup/room-types/${roomTypeId}/photos`, {
        method: "POST",
        body: fd,
      });
      await loadSectionData();
      notify("Photo resized to WebP (<=200KB) and saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Photo upload failed");
    }
  }

  async function handleDeletePhoto(roomTypeId: string, photoId: string) {
    await apiRequest(`/manager/hotel-setup/room-types/${roomTypeId}/photos/${photoId}`, {
      method: "DELETE",
    });
    await loadSectionData();
  }

  async function handleSaveRoom(e: FormEvent) {
    e.preventDefault();
    setSubmittingModal(true);
    setError(null);
    try {
      const payload = {
        number: roomNumber.trim(),
        floor: Number(roomFloor),
        room_type: roomTypeSel.trim() || "Standard",
        connecting_room: roomConnecting.trim() || null,
        status: roomStatus,
      };
      if (editingRoom) {
        await apiRequest(`/manager/hotel-setup/rooms/${editingRoom.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await apiRequest("/manager/hotel-setup/rooms", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setRoomFormOpen(false);
      await loadSectionData();
      notify("Room saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save room");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handleAddRoomRange(e: FormEvent) {
    e.preventDefault();
    setSubmittingModal(true);
    setError(null);
    try {
      const res = await apiRequest<{ created: number; skipped: string[] }>(
        "/manager/hotel-setup/rooms/range",
        {
          method: "POST",
          body: JSON.stringify({
            floor_start: Number(rangeStart),
            floor_end: Number(rangeEnd),
            rooms_per_floor: Number(rangePerFloor),
            room_type: rangeType.trim() || "Standard",
            status: "available",
          }),
        },
      );
      setRangeOpen(false);
      await loadSectionData();
      notify(`Created ${res.created} rooms (skipped ${res.skipped.length}).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create room range");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handleDeleteRoom(room: RoomRow) {
    setError(null);
    try {
      await apiRequest(`/manager/hotel-setup/rooms/${room.id}`, { method: "DELETE" });
      await loadSectionData();
      notify(`Room ${room.number} deleted.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete room");
    }
  }

  async function handleSaveRestaurant(e: FormEvent) {
    e.preventDefault();
    setSubmittingModal(true);
    setError(null);
    try {
      const payload = {
        name: restName.trim(),
        cuisine: restCuisine.trim(),
        opening_hours: restHours,
        slot_length: Number(restSlotLen),
        seats_per_slot: Number(restSeats),
        max_party_size: Number(restParty),
        in_room_dining: restInRoom,
        auto_confirm: restAutoConfirm,
        min_lead_hours: Number(restMinLead),
        cancel_cutoff_hours: Number(restCancelCutoff),
        approval_above_party: Number(restApprovalAbove),
        request_timeout_minutes: Number(restReqTimeout),
      };
      if (editingRest) {
        await apiRequest(`/manager/hotel-setup/restaurants/${editingRest.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await apiRequest("/manager/hotel-setup/restaurants", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setRestOpen(false);
      await loadSectionData();
      notify("Restaurant saved and 14-day slots generated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save restaurant");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handlePatchSlot(slot: SlotRow, updates: { blocked?: boolean; seats_total?: number }) {
    setError(null);
    try {
      await apiRequest(`/manager/hotel-setup/slots/${slot.id}`, {
        method: "PATCH",
        body: JSON.stringify(updates),
      });
      if (selectedRestId) await loadSlots(selectedRestId);
      notify("Slot updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update slot");
    }
  }

  async function handleSaveInventory(e: FormEvent) {
    e.preventDefault();
    setSubmittingModal(true);
    setError(null);
    try {
      const subs = invSubs
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      if (editingInv) {
        await apiRequest(`/manager/hotel-setup/inventory/${editingInv.id}`, {
          method: "PUT",
          body: JSON.stringify({
            name: invName.trim(),
            category: invCategory.trim(),
            unit: invUnit.trim(),
            low_threshold: Number(invThresh),
            substitutes: subs,
          }),
        });
      } else {
        await apiRequest("/manager/hotel-setup/inventory", {
          method: "POST",
          body: JSON.stringify({
            name: invName.trim(),
            category: invCategory.trim(),
            unit: invUnit.trim(),
            stock: Number(invStock),
            low_threshold: Number(invThresh),
            substitutes: subs,
          }),
        });
      }
      setInvOpen(false);
      await loadSectionData();
      notify("Inventory item saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save inventory item");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handleRestock(e: FormEvent) {
    e.preventDefault();
    if (!restockTarget) return;
    setSubmittingModal(true);
    setError(null);
    try {
      await apiRequest(`/manager/hotel-setup/inventory/${restockTarget.id}/restock`, {
        method: "POST",
        body: JSON.stringify({ amount: Number(restockAmt), note: "Manager restock" }),
      });
      setRestockTarget(null);
      await loadSectionData();
      notify("Stock restocked and audited.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Restock failed");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handleAdjust(e: FormEvent) {
    e.preventDefault();
    if (!adjustTarget) return;
    setSubmittingModal(true);
    setError(null);
    try {
      await apiRequest(`/manager/hotel-setup/inventory/${adjustTarget.id}/adjust`, {
        method: "POST",
        body: JSON.stringify({ delta: Number(adjustDelta), reason: adjustReason.trim() }),
      });
      setAdjustTarget(null);
      setAdjustReason("");
      await loadSectionData();
      notify("Stock adjusted and audited.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Adjust failed");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handleSaveDepartments() {
    setSavingDepts(true);
    setError(null);
    try {
      await apiRequest("/manager/hotel-setup/departments", {
        method: "PUT",
        body: JSON.stringify({ departments }),
      });
      notify("Department SLAs & capacities saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save departments");
    } finally {
      setSavingDepts(false);
    }
  }

  async function handleSaveApprovalRules() {
    setSavingRules(true);
    setError(null);
    try {
      const rulesMap = Object.fromEntries(approvalRules.map((r) => [r.key, r.enabled]));
      await apiRequest("/manager/hotel-setup/approval-rules", {
        method: "PUT",
        body: JSON.stringify({ rules: rulesMap }),
      });
      notify("Approval rules saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save approval rules");
    } finally {
      setSavingRules(false);
    }
  }

  async function handleSaveInfo(e: FormEvent) {
    e.preventDefault();
    setSubmittingModal(true);
    setError(null);
    try {
      const payload = {
        title: infoTitle.trim(),
        text: infoText.trim(),
        language: infoLang.trim().toLowerCase(),
        public: infoPublic,
      };
      if (editingInfo) {
        await apiRequest(`/manager/hotel-setup/info/${editingInfo.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await apiRequest("/manager/hotel-setup/info", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setInfoOpen(false);
      await loadSectionData();
      notify("Hotel info entry saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save info entry");
    } finally {
      setSubmittingModal(false);
    }
  }

  async function handlePreviewCsv(file: File) {
    if (!csvTarget) return;
    setCsvBusy(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await apiRequest<CsvPreviewResult>(
        `/manager/hotel-setup/${csvTarget}/import/preview`,
        { method: "POST", body: fd },
      );
      setCsvPreview(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "CSV preview failed");
    } finally {
      setCsvBusy(false);
    }
  }

  async function handleCommitCsv() {
    if (!csvTarget || !csvPreview || csvPreview.valid_rows.length === 0) return;
    setCsvBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ imported: number }>(
        `/manager/hotel-setup/${csvTarget}/import/commit`,
        {
          method: "POST",
          body: JSON.stringify({ rows: csvPreview.valid_rows }),
        },
      );
      setCsvTarget(null);
      setCsvPreview(null);
      await loadSectionData();
      notify(`Imported ${res.imported} ${csvTarget} row(s).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "CSV import failed");
    } finally {
      setCsvBusy(false);
    }
  }

  async function handleSandboxSeed() {
    setError(null);
    try {
      await apiRequest("/manager/sandbox/reset", { method: "POST" });
      await loadSectionData();
      notify("Sandbox demo data seeded.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sandbox seed failed");
    }
  }

  const subTabs: { key: SetupSection; label: string; icon: typeof Building2 }[] = [
    { key: "profile", label: "Profile & Emergency", icon: Building2 },
    { key: "rooms", label: "Room Types & Rooms", icon: BedDouble },
    { key: "restaurants", label: "Restaurants & Slots", icon: UtensilsCrossed },
    { key: "inventory", label: "Inventory", icon: Package },
    { key: "departments", label: "Departments & SLA", icon: Clock },
    { key: "approvals", label: "Approval Rules", icon: ShieldCheck },
    { key: "info", label: "Hotel Info Base", icon: BookOpen },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-semibold text-navy-950">Hotel setup</h1>
          <p className="text-xs text-muted">
            Configure your property profile, rooms, dining slots, inventory, SLAs, and guest info base.
          </p>
        </div>
        {profile?.slug === "al-noor-grand-dubai" && (
          <Button size="sm" variant="secondary" onClick={() => void handleSandboxSeed()}>
            Seed sample data (demo hotel)
          </Button>
        )}
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-danger/40 bg-danger/10 px-4 py-3 text-xs text-danger">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {toast && <Toast tone="success" message={toast} />}

      {/* Setup Checklist (auto-hides once all steps are completed) */}
      {checklist && checklist.completed < checklist.total && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-muted">
                Setup checklist
              </div>
              <div className="mt-0.5 font-display text-lg font-semibold text-navy-950">
                {checklist.completed} of {checklist.total} steps completed
              </div>
            </div>
            <div className="h-2 w-48 overflow-hidden rounded-full bg-sand">
              <div
                className="h-full bg-gold-500 transition-all"
                style={{ width: `${(checklist.completed / Math.max(1, checklist.total)) * 100}%` }}
              />
            </div>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            {checklist.items.map((item) => (
              <button
                key={item.key}
                type="button"
                onClick={() => jumpFromChecklist(item.key)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                  item.done
                    ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                    : "border-line bg-paper text-navy-950 hover:border-gold-500"
                }`}
              >
                {item.done ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                ) : (
                  <Circle className="h-3.5 w-3.5 text-muted" />
                )}
                <span>{item.label}</span>
                {item.count > 0 && <span className="font-mono text-[11px]">({item.count})</span>}
              </button>
            ))}
          </div>
        </Card>
      )}

      {/* Sub-tabs */}
      <div className="flex flex-wrap gap-2 border-b border-line pb-3">
        {subTabs.map((t) => {
          const Icon = t.icon;
          const active = section === t.key;
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => setSection(t.key)}
              className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs transition ${
                active
                  ? "border border-gold-500 bg-gold-500 font-semibold text-navy-950 shadow-sm"
                  : "border border-line bg-paper font-medium text-ink hover:border-gold-500"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{t.label}</span>
            </button>
          );
        })}
      </div>

      {/* 1. Profile & Emergency */}
      {section === "profile" && profile && (
        <Card>
          <form onSubmit={(e) => void handleSaveProfile(e)} className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2">
              <Input
                label="Hotel name"
                required
                value={profile.name}
                onChange={(e) => setProfile({ ...profile, name: e.target.value })}
              />
              <Input
                label="Phone"
                value={profile.phone}
                onChange={(e) => setProfile({ ...profile, phone: e.target.value })}
                placeholder="+971 4 000 0000"
              />
              <Input
                label="Address"
                value={profile.address}
                onChange={(e) => setProfile({ ...profile, address: e.target.value })}
                placeholder="Street, City, Country"
              />
              <div className="grid grid-cols-3 gap-2">
                <Input
                  label="Check-in"
                  value={profile.check_in_time}
                  onChange={(e) => setProfile({ ...profile, check_in_time: e.target.value })}
                  placeholder="15:00"
                />
                <Input
                  label="Check-out"
                  value={profile.check_out_time}
                  onChange={(e) => setProfile({ ...profile, check_out_time: e.target.value })}
                  placeholder="12:00"
                />
                <Input
                  label="Currency"
                  value={profile.currency}
                  onChange={(e) => setProfile({ ...profile, currency: e.target.value })}
                  placeholder="Currency code"
                />
              </div>
              <Input
                label="Languages offered (comma-separated)"
                value={langInput}
                onChange={(e) => setLangInput(e.target.value)}
                placeholder="en, ar, hi, ru"
              />
              <Input
                label="Default reply language"
                value={profile.default_reply_language}
                onChange={(e) =>
                  setProfile({ ...profile, default_reply_language: e.target.value })
                }
                placeholder="en"
              />
            </div>

            <div className="border-t border-line pt-4">
              <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
                Emergency numbers (used dynamically in guest emergency replies)
              </div>
              <div className="grid gap-3 sm:grid-cols-4">
                <Input
                  label="Ambulance"
                  value={profile.emergency_numbers.ambulance}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      emergency_numbers: { ...profile.emergency_numbers, ambulance: e.target.value },
                    })
                  }
                />
                <Input
                  label="Police"
                  value={profile.emergency_numbers.police}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      emergency_numbers: { ...profile.emergency_numbers, police: e.target.value },
                    })
                  }
                />
                <Input
                  label="Fire"
                  value={profile.emergency_numbers.fire}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      emergency_numbers: { ...profile.emergency_numbers, fire: e.target.value },
                    })
                  }
                />
                <Input
                  label="Security desk"
                  value={profile.emergency_numbers.security_desk}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      emergency_numbers: {
                        ...profile.emergency_numbers,
                        security_desk: e.target.value,
                      },
                    })
                  }
                />
              </div>
            </div>

            <div className="flex justify-end">
              <Button type="submit" disabled={savingProfile}>
                {savingProfile ? "Saving..." : "Save profile"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {/* 2. Room Types & Rooms */}
      {section === "rooms" && (
        <div className="space-y-6">
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-lg font-semibold text-navy-950">Room types</h2>
              <Button
                size="sm"
                onClick={() => {
                  setEditingRt(null);
                  setRtName("");
                  setRtDesc("");
                  setRtCap("2");
                  setRtBed("King");
                  setRtAmenities("Wi-Fi, AC, Smart TV");
                  setRtRate("450");
                  setRtFormOpen(true);
                }}
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Add room type</span>
              </Button>
            </div>
            {roomTypes.length === 0 ? (
              <p className="mt-3 text-xs text-muted">No room types configured yet.</p>
            ) : (
              <div className="mt-4 space-y-3">
                {roomTypes.map((rt) => (
                  <div
                    key={rt.id}
                    className="rounded-xl border border-line bg-paper p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-semibold text-navy-950">{rt.name}</span>{" "}
                        <span className="text-muted">
                          · {rt.bed_type} · Cap {rt.capacity} · {rt.nightly_rate}/night
                        </span>
                        {rt.description && <p className="mt-0.5 text-muted">{rt.description}</p>}
                      </div>
                      <div className="flex items-center gap-2">
                        {rt.photos.length < 4 && (
                          <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-line px-2.5 py-1.5 text-xs font-medium hover:border-gold-500">
                            <ImagePlus className="h-3.5 w-3.5" />
                            <span>Photo ({rt.photos.length}/4)</span>
                            <input
                              type="file"
                              accept="image/*"
                              className="hidden"
                              onChange={(e) => {
                                const f = e.target.files?.[0];
                                if (f) void handleUploadPhoto(rt.id, f);
                                e.target.value = "";
                              }}
                            />
                          </label>
                        )}
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            setEditingRt(rt);
                            setRtName(rt.name);
                            setRtDesc(rt.description);
                            setRtCap(String(rt.capacity));
                            setRtBed(rt.bed_type);
                            setRtAmenities(rt.amenities.join(", "));
                            setRtRate(String(rt.nightly_rate));
                            setRtFormOpen(true);
                          }}
                        >
                          Edit
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            try {
                              await apiRequest(`/manager/hotel-setup/room-types/${rt.id}`, {
                                method: "DELETE",
                              });
                              await loadSectionData();
                              notify("Room type deleted.");
                            } catch (err) {
                              setError(
                                err instanceof ApiError ? err.message : "Failed to delete room type",
                              );
                            }
                          }}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-danger" />
                        </Button>
                      </div>
                    </div>
                    {rt.photos.length > 0 && (
                      <div className="mt-2.5 flex flex-wrap gap-2">
                        {rt.photos.map((pid) => (
                          <RoomPhotoThumb
                            key={pid}
                            roomTypeId={rt.id}
                            photoId={pid}
                            onDelete={() => void handleDeletePhoto(rt.id, pid)}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-lg font-semibold text-navy-950">
                Rooms ({rooms.length})
              </h2>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setCsvTarget("rooms");
                    setCsvPreview(null);
                  }}
                >
                  <Upload className="h-3.5 w-3.5" />
                  <span>Import CSV</span>
                </Button>
                <Button size="sm" variant="secondary" onClick={() => setRangeOpen(true)}>
                  Add range
                </Button>
                <Button
                  size="sm"
                  onClick={() => {
                    setEditingRoom(null);
                    setRoomNumber("");
                    setRoomFloor("1");
                    setRoomConnecting("");
                    setRoomStatus("available");
                    setRoomFormOpen(true);
                  }}
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>Add room</span>
                </Button>
              </div>
            </div>
            {rooms.length === 0 ? (
              <p className="mt-3 text-xs text-muted">No rooms added yet.</p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-line text-[11px] uppercase text-muted">
                      <th className="py-2 pr-3">Room</th>
                      <th className="py-2 pr-3">Floor</th>
                      <th className="py-2 pr-3">Type</th>
                      <th className="py-2 pr-3">Connecting</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rooms.map((r) => (
                      <tr key={r.id} className="border-b border-line/60">
                        <td className="py-2 pr-3 font-mono font-semibold">{r.number}</td>
                        <td className="py-2 pr-3">{r.floor}</td>
                        <td className="py-2 pr-3">{r.type}</td>
                        <td className="py-2 pr-3">{r.connecting_room ?? "—"}</td>
                        <td className="py-2 pr-3">
                          <Badge tone={r.status === "available" ? "success" : "warning"}>
                            {r.status}
                          </Badge>
                        </td>
                        <td className="py-2 text-right">
                          <div className="inline-flex gap-1.5">
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => {
                                setEditingRoom(r);
                                setRoomNumber(r.number);
                                setRoomFloor(String(r.floor));
                                setRoomTypeSel(r.type);
                                setRoomConnecting(r.connecting_room ?? "");
                                setRoomStatus(r.status);
                                setRoomFormOpen(true);
                              }}
                            >
                              Edit
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => void handleDeleteRoom(r)}
                            >
                              <Trash2 className="h-3.5 w-3.5 text-danger" />
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* 3. Restaurants & 14-day Slots */}
      {section === "restaurants" && (
        <div className="space-y-6">
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-lg font-semibold text-navy-950">Restaurants</h2>
              <Button
                size="sm"
                onClick={() => {
                  setEditingRest(null);
                  setRestName("");
                  setRestCuisine("");
                  setRestSlotLen("60");
                  setRestSeats("24");
                  setRestParty("8");
                  setRestInRoom(false);
                  setRestAutoConfirm(true);
                  setRestMinLead("2");
                  setRestCancelCutoff("2");
                  setRestApprovalAbove("8");
                  setRestReqTimeout("60");
                  setRestHours(defaultOpeningHours());
                  setRestOpen(true);
                }}
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Add restaurant</span>
              </Button>
            </div>
            {restaurants.length === 0 ? (
              <p className="mt-3 text-xs text-muted">No restaurants configured yet.</p>
            ) : (
              <div className="mt-4 space-y-2.5">
                {restaurants.map((r) => (
                  <div
                    key={r.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-paper p-3 text-xs"
                  >
                    <div>
                      <span className="font-semibold text-navy-950">{r.name}</span>{" "}
                      <span className="text-muted">
                        · {r.cuisine} · {r.slot_length}m slots · {r.seats_per_slot} seats/slot · Max
                        party {r.max_party_size}
                        {r.in_room_dining ? " · In-room dining" : ""}
                      </span>
                    </div>
                    <div className="flex gap-2">
                      <Button size="sm" variant="secondary" onClick={() => void loadSlots(r.id)}>
                        Manage 14-day slots
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setEditingRest(r);
                          setRestName(r.name);
                          setRestCuisine(r.cuisine);
                          setRestSlotLen(String(r.slot_length));
                          setRestSeats(String(r.seats_per_slot));
                          setRestParty(String(r.max_party_size));
                          setRestInRoom(r.in_room_dining);
                          setRestAutoConfirm(r.auto_confirm !== false);
                          setRestMinLead(String(r.min_lead_hours ?? 2));
                          setRestCancelCutoff(String(r.cancel_cutoff_hours ?? 2));
                          setRestApprovalAbove(String(r.approval_above_party ?? 8));
                          setRestReqTimeout(String(r.request_timeout_minutes ?? 60));
                          setRestHours(r.opening_hours || defaultOpeningHours());
                          setRestOpen(true);
                        }}
                      >
                        Edit
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {selectedRestId && (
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-display text-base font-semibold text-navy-950">
                  Generated dining slots (next 14 days)
                </h3>
                <div className="flex items-center gap-2">
                  <Input
                    type="date"
                    value={slotDateFilter}
                    onChange={(e) => {
                      setSlotDateFilter(e.target.value);
                      void loadSlots(selectedRestId, e.target.value);
                    }}
                  />
                </div>
              </div>
              <div className="mt-3 max-h-96 overflow-y-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-line text-[11px] uppercase text-muted">
                      <th className="py-2 pr-3">Date</th>
                      <th className="py-2 pr-3">Time</th>
                      <th className="py-2 pr-3">Seats</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {slots.map((s) => (
                      <tr key={s.id} className="border-b border-line/60">
                        <td className="py-1.5 pr-3 font-mono">{s.date}</td>
                        <td className="py-1.5 pr-3 font-mono">{s.time}</td>
                        <td className="py-1.5 pr-3">
                          {s.seats_booked}/{s.seats_total}
                        </td>
                        <td className="py-1.5 pr-3">
                          <Badge tone={s.blocked ? "danger" : "success"}>
                            {s.blocked ? "blocked" : "open"}
                          </Badge>
                        </td>
                        <td className="py-1.5 text-right">
                          <div className="inline-flex gap-1.5">
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => void handlePatchSlot(s, { blocked: !s.blocked })}
                            >
                              {s.blocked ? "Unblock" : "Block"}
                            </Button>
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => {
                                const val = window.prompt("New seats total:", String(s.seats_total));
                                if (val !== null && !Number.isNaN(Number(val))) {
                                  void handlePatchSlot(s, { seats_total: Number(val) });
                                }
                              }}
                            >
                              Seats
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </div>
      )}

      {/* 4. Inventory */}
      {section === "inventory" && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-lg font-semibold text-navy-950">
              Inventory ({inventory.length})
            </h2>
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  setCsvTarget("inventory");
                  setCsvPreview(null);
                }}
              >
                <Upload className="h-3.5 w-3.5" />
                <span>Import CSV</span>
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  setEditingInv(null);
                  setInvName("");
                  setInvCategory("linens");
                  setInvUnit("pcs");
                  setInvStock("50");
                  setInvThresh("10");
                  setInvSubs("");
                  setInvOpen(true);
                }}
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Add item</span>
              </Button>
            </div>
          </div>
          {inventory.length === 0 ? (
            <p className="mt-3 text-xs text-muted">No inventory items added yet.</p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-line text-[11px] uppercase text-muted">
                    <th className="py-2 pr-3">Item</th>
                    <th className="py-2 pr-3">Category</th>
                    <th className="py-2 pr-3">Stock</th>
                    <th className="py-2 pr-3">Threshold</th>
                    <th className="py-2 pr-3">Substitutes</th>
                    <th className="py-2 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {inventory.map((item) => (
                    <tr key={item.id} className="border-b border-line/60">
                      <td className="py-2 pr-3 font-semibold">{item.name}</td>
                      <td className="py-2 pr-3">{item.category}</td>
                      <td className="py-2 pr-3 font-mono">
                        {item.stock} {item.unit}
                      </td>
                      <td className="py-2 pr-3 font-mono">{item.low_threshold}</td>
                      <td className="py-2 pr-3 text-muted">
                        {item.substitutes?.join(", ") || "—"}
                      </td>
                      <td className="py-2 text-right">
                        <div className="inline-flex gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => {
                              setRestockTarget(item);
                              setRestockAmt("20");
                            }}
                          >
                            +Restock
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => {
                              setAdjustTarget(item);
                              setAdjustDelta("-1");
                              setAdjustReason("");
                            }}
                          >
                            Adjust
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => {
                              setEditingInv(item);
                              setInvName(item.name);
                              setInvCategory(item.category);
                              setInvUnit(item.unit);
                              setInvStock(String(item.stock));
                              setInvThresh(String(item.low_threshold));
                              setInvSubs((item.substitutes || []).join(", "));
                              setInvOpen(true);
                            }}
                          >
                            Edit
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {/* 5. Departments & SLA */}
      {section === "departments" && (
        <Card>
          <div className="flex items-center justify-between">
            <h2 className="font-display text-lg font-semibold text-navy-950">
              Departments &amp; SLA (minutes)
            </h2>
            <Button size="sm" disabled={savingDepts} onClick={() => void handleSaveDepartments()}>
              {savingDepts ? "Saving..." : "Save department SLAs"}
            </Button>
          </div>
          <div className="mt-4 space-y-4">
            {Object.entries(departments).map(([dept, cfg]) => (
              <div key={dept} className="rounded-xl border border-line bg-paper p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold uppercase tracking-wider text-navy-950">
                    {dept.replace("_", " ")}
                  </span>
                  <div className="flex items-center gap-2">
                    <span className="text-muted">Default staff capacity:</span>
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={cfg.staff_capacity}
                      onChange={(e) =>
                        setDepartments({
                          ...departments,
                          [dept]: { ...cfg, staff_capacity: Number(e.target.value) || 1 },
                        })
                      }
                      className="w-16 rounded-lg border border-line bg-ivory px-2 py-1 font-mono"
                    />
                  </div>
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-4">
                  {PRIORITIES.map((prio) => (
                    <div key={prio} className="rounded-lg border border-line/70 bg-ivory p-2">
                      <div className="font-semibold uppercase text-muted">{prio}</div>
                      <div className="mt-1.5 flex items-center justify-between gap-1">
                        <span>Ack (m)</span>
                        <input
                          type="number"
                          min={1}
                          value={cfg.sla[prio].acknowledge_minutes}
                          onChange={(e) =>
                            setDepartments({
                              ...departments,
                              [dept]: {
                                ...cfg,
                                sla: {
                                  ...cfg.sla,
                                  [prio]: {
                                    ...cfg.sla[prio],
                                    acknowledge_minutes: Number(e.target.value) || 1,
                                  },
                                },
                              },
                            })
                          }
                          className="w-14 rounded border border-line bg-paper px-1.5 py-0.5 font-mono"
                        />
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-1">
                        <span>Done (m)</span>
                        <input
                          type="number"
                          min={1}
                          value={cfg.sla[prio].complete_minutes}
                          onChange={(e) =>
                            setDepartments({
                              ...departments,
                              [dept]: {
                                ...cfg,
                                sla: {
                                  ...cfg.sla,
                                  [prio]: {
                                    ...cfg.sla[prio],
                                    complete_minutes: Number(e.target.value) || 1,
                                  },
                                },
                              },
                            })
                          }
                          className="w-14 rounded border border-line bg-paper px-1.5 py-0.5 font-mono"
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* 6. Approval Rules */}
      {section === "approvals" && (
        <Card>
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-display text-lg font-semibold text-navy-950">Approval rules</h2>
              <p className="text-xs text-muted">
                Choose which restricted guest actions require manager approval.
              </p>
            </div>
            <Button size="sm" disabled={savingRules} onClick={() => void handleSaveApprovalRules()}>
              {savingRules ? "Saving..." : "Save rules"}
            </Button>
          </div>
          <div className="mt-4 space-y-2">
            {approvalRules.map((rule) => (
              <label
                key={rule.key}
                className="flex cursor-pointer items-center justify-between rounded-xl border border-line bg-paper p-3 text-xs"
              >
                <div>
                  <div className="font-semibold text-navy-950">{rule.key}</div>
                  <div className="text-muted">{rule.description}</div>
                </div>
                <input
                  type="checkbox"
                  checked={rule.enabled}
                  onChange={(e) =>
                    setApprovalRules((prev) =>
                      prev.map((r) =>
                        r.key === rule.key ? { ...r, enabled: e.target.checked } : r,
                      ),
                    )
                  }
                  className="h-4 w-4 accent-gold-500"
                />
              </label>
            ))}
          </div>
        </Card>
      )}

      {/* 7. Hotel Info Base */}
      {section === "info" && (
        <Card>
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-display text-lg font-semibold text-navy-950">Hotel info base</h2>
              <p className="text-xs text-muted">
                FAQs (breakfast times, pool, Wi-Fi, parking, policies) used by the AI concierge.
              </p>
            </div>
            <Button
              size="sm"
              onClick={() => {
                setEditingInfo(null);
                setInfoTitle("");
                setInfoText("");
                setInfoLang(profile?.default_reply_language || "en");
                setInfoPublic(true);
                setInfoOpen(true);
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Add entry</span>
            </Button>
          </div>
          {infoEntries.length === 0 ? (
            <p className="mt-3 text-xs text-muted">No info entries added yet.</p>
          ) : (
            <div className="mt-4 space-y-2.5">
              {infoEntries.map((entry) => (
                <div
                  key={entry.id}
                  className="flex flex-wrap items-start justify-between gap-2 rounded-xl border border-line bg-paper p-3 text-xs"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-navy-950">{entry.title}</span>
                      <Badge tone="gold">{entry.language}</Badge>
                      <Badge tone={entry.public !== false ? "success" : "neutral"}>
                        {entry.public !== false ? "Public" : "Internal"}
                      </Badge>
                    </div>
                    <p className="mt-1 whitespace-pre-wrap text-muted">{entry.text}</p>
                  </div>
                  <div className="flex gap-1.5">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setEditingInfo(entry);
                        setInfoTitle(entry.title);
                        setInfoText(entry.text);
                        setInfoLang(entry.language);
                        setInfoPublic(entry.public !== false);
                        setInfoOpen(true);
                      }}
                    >
                      Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={async () => {
                        await apiRequest(`/manager/hotel-setup/info/${entry.id}`, {
                          method: "DELETE",
                        });
                        await loadSectionData();
                        notify("Entry deleted.");
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5 text-danger" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Room Type Modal */}
      <Modal
        open={rtFormOpen}
        onClose={() => setRtFormOpen(false)}
        title={editingRt ? "Edit room type" : "Add room type"}
      >
        <form onSubmit={(e) => void handleSaveRoomType(e)} className="space-y-3">
          <Input label="Name" tone="dark" required value={rtName} onChange={(e) => setRtName(e.target.value)} />
          <Input label="Description" tone="dark" value={rtDesc} onChange={(e) => setRtDesc(e.target.value)} />
          <div className="grid grid-cols-3 gap-2">
            <Input label="Capacity" tone="dark" type="number" required value={rtCap} onChange={(e) => setRtCap(e.target.value)} />
            <Input label="Bed type" tone="dark" required value={rtBed} onChange={(e) => setRtBed(e.target.value)} />
            <Input label="Nightly rate" tone="dark" type="number" required value={rtRate} onChange={(e) => setRtRate(e.target.value)} />
          </div>
          <Input label="Amenities (comma-separated)" tone="dark" value={rtAmenities} onChange={(e) => setRtAmenities(e.target.value)} />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setRtFormOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? (editingRt ? "Saving..." : "Creating...") : "Save room type"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Room Modal */}
      <Modal
        open={roomFormOpen}
        onClose={() => setRoomFormOpen(false)}
        title={editingRoom ? `Edit room ${editingRoom.number}` : "Add room"}
      >
        <form onSubmit={(e) => void handleSaveRoom(e)} className="space-y-3">
          <div className="grid grid-cols-2 gap-2">
            <Input label="Room number" tone="dark" required value={roomNumber} onChange={(e) => setRoomNumber(e.target.value)} />
            <Input label="Floor" tone="dark" type="number" required value={roomFloor} onChange={(e) => setRoomFloor(e.target.value)} />
          </div>
          {roomTypes.length > 0 ? (
            <Select label="Room type" tone="dark" value={roomTypeSel} onChange={(e) => setRoomTypeSel(e.target.value)}>
              {roomTypes.map((rt) => (
                <option key={rt.id} value={rt.name}>{rt.name}</option>
              ))}
            </Select>
          ) : (
            <Input label="Room type" tone="dark" required value={roomTypeSel} onChange={(e) => setRoomTypeSel(e.target.value)} />
          )}
          <div className="grid grid-cols-2 gap-2">
            <Input label="Connecting room (optional)" tone="dark" value={roomConnecting} onChange={(e) => setRoomConnecting(e.target.value)} />
            <Select label="Status" tone="dark" value={roomStatus} onChange={(e) => setRoomStatus(e.target.value as RoomRow["status"])}>
              <option value="available">available</option>
              <option value="occupied">occupied</option>
              <option value="maintenance">maintenance</option>
              <option value="inactive">inactive</option>
            </Select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setRoomFormOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? (editingRoom ? "Saving..." : "Creating...") : "Save room"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Room Range Modal */}
      <Modal open={rangeOpen} onClose={() => setRangeOpen(false)} title="Add room range">
        <form onSubmit={(e) => void handleAddRoomRange(e)} className="space-y-3">
          <div className="grid grid-cols-3 gap-2">
            <Input label="Start floor" tone="dark" type="number" required value={rangeStart} onChange={(e) => setRangeStart(e.target.value)} />
            <Input label="End floor" tone="dark" type="number" required value={rangeEnd} onChange={(e) => setRangeEnd(e.target.value)} />
            <Input label="Rooms / floor" tone="dark" type="number" required value={rangePerFloor} onChange={(e) => setRangePerFloor(e.target.value)} />
          </div>
          {roomTypes.length > 0 ? (
            <Select label="Room type" tone="dark" value={rangeType} onChange={(e) => setRangeType(e.target.value)}>
              {roomTypes.map((rt) => (
                <option key={rt.id} value={rt.name}>{rt.name}</option>
              ))}
            </Select>
          ) : (
            <Input label="Room type" tone="dark" required value={rangeType} onChange={(e) => setRangeType(e.target.value)} />
          )}
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setRangeOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? "Creating rooms..." : "Create rooms"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Restaurant Modal */}
      <Modal open={restOpen} onClose={() => setRestOpen(false)} title={editingRest ? "Edit restaurant" : "Add restaurant"}>
        <form onSubmit={(e) => void handleSaveRestaurant(e)} className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-2">
            <Input label="Name" tone="dark" required value={restName} onChange={(e) => setRestName(e.target.value)} />
            <Input label="Cuisine" tone="dark" required value={restCuisine} onChange={(e) => setRestCuisine(e.target.value)} />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <Input label="Slot length (m)" tone="dark" type="number" required value={restSlotLen} onChange={(e) => setRestSlotLen(e.target.value)} />
            <Input label="Seats / slot" tone="dark" type="number" required value={restSeats} onChange={(e) => setRestSeats(e.target.value)} />
            <Input label="Max party" tone="dark" type="number" required value={restParty} onChange={(e) => setRestParty(e.target.value)} />
          </div>
          <label className="flex items-center gap-2 text-slate-200">
            <input type="checkbox" checked={restInRoom} onChange={(e) => setRestInRoom(e.target.checked)} />
            <span>Supports in-room dining</span>
          </label>
          <label className="flex items-center gap-2 text-slate-200">
            <input type="checkbox" checked={restAutoConfirm} onChange={(e) => setRestAutoConfirm(e.target.checked)} />
            <span>Auto-confirm bookings (unless above approval threshold)</span>
          </label>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Input label="Min lead (h)" tone="dark" type="number" min={0} value={restMinLead} onChange={(e) => setRestMinLead(e.target.value)} />
            <Input label="Cancel cutoff (h)" tone="dark" type="number" min={0} value={restCancelCutoff} onChange={(e) => setRestCancelCutoff(e.target.value)} />
            <Input label="Approval > party" tone="dark" type="number" min={1} value={restApprovalAbove} onChange={(e) => setRestApprovalAbove(e.target.value)} />
            <Input label="Request timeout (m)" tone="dark" type="number" min={5} value={restReqTimeout} onChange={(e) => setRestReqTimeout(e.target.value)} />
          </div>
          <div className="space-y-1.5 border-t border-gold-500/20 pt-2">
            <div className="font-semibold uppercase text-gold-300">Opening hours</div>
            {WEEKDAYS.map((day) => {
              const h = restHours[day] || { open: "07:00", close: "23:00", closed: false };
              return (
                <div key={day} className="grid grid-cols-[2.75rem_1fr_1fr_auto] items-center gap-2">
                  <span className="uppercase text-slate-300">{day}</span>
                  <input
                    type="time"
                    disabled={h.closed}
                    value={h.open}
                    onChange={(e) => setRestHours({ ...restHours, [day]: { ...h, open: e.target.value } })}
                    className="rounded border border-gold-500/25 bg-navy-950 px-2 py-1 text-ivory"
                  />
                  <input
                    type="time"
                    disabled={h.closed}
                    value={h.close}
                    onChange={(e) => setRestHours({ ...restHours, [day]: { ...h, close: e.target.value } })}
                    className="rounded border border-gold-500/25 bg-navy-950 px-2 py-1 text-ivory"
                  />
                  <label className="flex items-center gap-1 text-slate-300">
                    <input
                      type="checkbox"
                      checked={h.closed}
                      onChange={(e) => setRestHours({ ...restHours, [day]: { ...h, closed: e.target.checked } })}
                    />
                    <span>Closed</span>
                  </label>
                </div>
              );
            })}
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setRestOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? "Generating slots..." : "Save & generate 14d slots"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Inventory Modal */}
      <Modal open={invOpen} onClose={() => setInvOpen(false)} title={editingInv ? "Edit item" : "Add inventory item"}>
        <form onSubmit={(e) => void handleSaveInventory(e)} className="space-y-3">
          <Input label="Item name" tone="dark" required value={invName} onChange={(e) => setInvName(e.target.value)} />
          <div className="grid grid-cols-2 gap-2">
            <Input label="Category" tone="dark" required value={invCategory} onChange={(e) => setInvCategory(e.target.value)} />
            <Input label="Unit" tone="dark" required value={invUnit} onChange={(e) => setInvUnit(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-2">
            {!editingInv && (
              <Input label="Initial stock" tone="dark" type="number" required value={invStock} onChange={(e) => setInvStock(e.target.value)} />
            )}
            <Input label="Low threshold" tone="dark" type="number" required value={invThresh} onChange={(e) => setInvThresh(e.target.value)} />
          </div>
          <Input label="Substitutes (comma-separated)" tone="dark" value={invSubs} onChange={(e) => setInvSubs(e.target.value)} />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setInvOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? (editingInv ? "Saving..." : "Creating...") : "Save item"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Restock Modal */}
      <Modal open={Boolean(restockTarget)} onClose={() => setRestockTarget(null)} title={`Restock ${restockTarget?.name ?? ""}`}>
        <form onSubmit={(e) => void handleRestock(e)} className="space-y-3">
          <Input label="Add quantity (+N)" tone="dark" type="number" min={1} required value={restockAmt} onChange={(e) => setRestockAmt(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setRestockTarget(null)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? "Restocking..." : "Confirm restock"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Adjust Modal */}
      <Modal open={Boolean(adjustTarget)} onClose={() => setAdjustTarget(null)} title={`Adjust ${adjustTarget?.name ?? ""}`}>
        <form onSubmit={(e) => void handleAdjust(e)} className="space-y-3">
          <Input label="Delta (e.g. -3 or 5)" tone="dark" type="number" required value={adjustDelta} onChange={(e) => setAdjustDelta(e.target.value)} />
          <Input label="Reason" tone="dark" required value={adjustReason} onChange={(e) => setAdjustReason(e.target.value)} placeholder="Damaged / audit count" />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setAdjustTarget(null)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? "Adjusting..." : "Confirm adjustment"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Hotel Info Modal */}
      <Modal open={infoOpen} onClose={() => setInfoOpen(false)} title={editingInfo ? "Edit info entry" : "Add hotel info entry"}>
        <form onSubmit={(e) => void handleSaveInfo(e)} className="space-y-3">
          <Input label="Title" tone="dark" required value={infoTitle} onChange={(e) => setInfoTitle(e.target.value)} placeholder="Breakfast hours" />
          <Input label="Language" tone="dark" required value={infoLang} onChange={(e) => setInfoLang(e.target.value)} placeholder="en" />
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Details</label>
            <textarea
              required
              rows={4}
              value={infoText}
              onChange={(e) => setInfoText(e.target.value)}
              className="w-full rounded-xl border border-gold-500/25 bg-navy-950 p-2.5 text-xs text-ivory"
            />
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={infoPublic}
              onChange={(e) => setInfoPublic(e.target.checked)}
              className="h-4 w-4 accent-gold-500"
            />
            <span>Show on public hotel page &amp; Ask Tamam concierge</span>
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" disabled={submittingModal} onClick={() => setInfoOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={submittingModal}>
              {submittingModal ? (editingInfo ? "Saving..." : "Creating...") : "Save entry"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* CSV Import Modal */}
      <Modal
        open={Boolean(csvTarget)}
        onClose={() => {
          setCsvTarget(null);
          setCsvPreview(null);
        }}
        title={`Import ${csvTarget ?? ""} CSV`}
        subtitle={
          csvTarget === "rooms"
            ? "Columns: number, floor, room_type, connecting_room, status"
            : "Columns: name, category, unit, stock, low_threshold, substitutes (;-separated)"
        }
      >
        <div className="space-y-3 text-xs">
          <input
            type="file"
            accept=".csv,text/csv"
            disabled={csvBusy}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handlePreviewCsv(f);
            }}
            className="block w-full text-slate-200"
          />
          {csvPreview && (
            <div className="space-y-2 rounded-xl border border-gold-500/20 bg-navy-950 p-3">
              <div className="flex justify-between">
                <span className="text-emerald-300">Valid rows: {csvPreview.valid_rows.length}</span>
                <span className="text-rose-300">Errors: {csvPreview.errors.length}</span>
              </div>
              {csvPreview.errors.length > 0 && (
                <ul className="max-h-40 space-y-1 overflow-y-auto text-[11px] text-rose-200">
                  {csvPreview.errors.map((err) => (
                    <li key={err.row}>
                      Row {err.row}: {err.error}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setCsvTarget(null);
                setCsvPreview(null);
              }}
            >
              Cancel
            </Button>
            <Button
              disabled={csvBusy || !csvPreview || csvPreview.valid_rows.length === 0}
              onClick={() => void handleCommitCsv()}
            >
              Import {csvPreview?.valid_rows.length ?? 0} valid row(s)
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

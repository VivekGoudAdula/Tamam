import {
  BedDouble,
  Building2,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  Image as ImageIcon,
  MapPin,
  Users,
  Utensils,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { AskTamamWidget } from "../components/public/AskTamamWidget";
import { BookingCheckoutModal, type AvailableRoomOption } from "../components/public/BookingCheckoutModal";
import { LeadEnquiryModal } from "../components/public/LeadEnquiryModal";
import { Badge, Button, Card, Skeleton } from "../components/ui";
import { API_URL } from "../lib/api";
import { formatStayRange } from "../lib/dates";

interface PublicRoomType {
  id: string;
  name: string;
  description: string;
  capacity: number;
  bed: string;
  amenities: string[];
  rate_per_night: number;
  photos: string[];
}

interface PublicRestaurant {
  id: string;
  name: string;
  cuisine: string;
  opening_hours: Record<string, { open?: string; close?: string; closed?: boolean }>;
}

interface PublicInfoEntry {
  id: string;
  title: string;
  text: string;
  language: string;
}

interface PublicHotelData {
  slug: string;
  name: string;
  tagline: string;
  about: string;
  address: string;
  city: string;
  country: string;
  check_in_time: string;
  check_out_time: string;
  currency: string;
  languages: string[];
  hero_photo_id: string | null;
  gallery: { id: string; order: number }[];
  room_types: PublicRoomType[];
  restaurants: PublicRestaurant[];
  info_entries: PublicInfoEntry[];
  modules?: {
    core: boolean;
    booking: boolean;
    tables: boolean;
    feedback: boolean;
    leads_concierge: boolean;
    voice?: boolean;
  };
}

interface AvailabilityRoomResult extends AvailableRoomOption {
  id: string;
  description: string;
  capacity: number;
  bed: string;
  amenities: string[];
  photos: string[];
  fits_guests: boolean;
  free_count: number;
  available: boolean;
}

interface AvailabilityResponse {
  check_in: string;
  check_out: string;
  nights: number;
  adults: number;
  children: number;
  currency: string;
  hold_minutes: number;
  cancellation_policy_text: string;
  room_types: AvailabilityRoomResult[];
}

function photoUrl(id: string, size: "thumb" | "medium" | "large" = "medium"): string {
  return `${API_URL}/public/photos/${encodeURIComponent(id)}?size=${size}`;
}

function upsertMeta(attr: "name" | "property", key: string, content: string) {
  let el = document.head.querySelector(`meta[${attr}="${key}"]`);
  if (!el) {
    el = document.createElement("meta");
    el.setAttribute(attr, key);
    document.head.appendChild(el);
  }
  el.setAttribute("content", content);
}

function summarizeHours(
  hours: Record<string, { open?: string; close?: string; closed?: boolean }>,
): string {
  const openDays = Object.entries(hours).filter(([, v]) => v && !v.closed && v.open && v.close);
  if (!openDays.length) return "Daily hours on request";
  const first = openDays[0][1];
  return `${first.open} – ${first.close} (${openDays.length} days/wk)`;
}

function RoomPhotoCarousel({
  photos,
  roomName,
}: {
  photos: string[];
  roomName: string;
}) {
  const [idx, setIdx] = useState(0);

  if (!photos.length) {
    return (
      <div className="flex h-52 w-full flex-col items-center justify-center gap-2 bg-gradient-to-br from-navy-900 via-navy-950 to-navy-800 text-gold-300/70">
        <Building2 className="h-8 w-8" />
        <span className="font-display text-sm tracking-wide">{roomName}</span>
      </div>
    );
  }

  return (
    <div className="relative h-52 w-full overflow-hidden bg-navy-950">
      <img
        src={photoUrl(photos[idx], "medium")}
        alt={`${roomName} view ${idx + 1}`}
        loading="lazy"
        className="h-full w-full object-cover"
      />
      {photos.length > 1 && (
        <>
          <button
            type="button"
            aria-label="Previous room photo"
            onClick={() => setIdx((prev) => (prev - 1 + photos.length) % photos.length)}
            className="absolute left-2 top-1/2 -translate-y-1/2 rounded-full bg-navy-950/75 p-1.5 text-ivory backdrop-blur hover:bg-navy-950"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <button
            type="button"
            aria-label="Next room photo"
            onClick={() => setIdx((prev) => (prev + 1) % photos.length)}
            className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full bg-navy-950/75 p-1.5 text-ivory backdrop-blur hover:bg-navy-950"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
          <div className="absolute bottom-2 inset-x-0 flex justify-center gap-1.5">
            {photos.map((p, i) => (
              <button
                key={p}
                type="button"
                aria-label={`Photo ${i + 1}`}
                onClick={() => setIdx(i)}
                className={`h-1.5 rounded-full transition-all ${
                  i === idx ? "w-4 bg-gold-500" : "w-1.5 bg-ivory/60"
                }`}
              />
            ))}
          </div>
        </>
      )}
    </div>
  );
}

/**
 * Public hotel landing page at /h/:slug with gallery lightbox, sticky enquiry bar,
 * room carousels, dining, public FAQs, and floating Ask Tamam concierge.
 */
export function PublicHotelPage() {
  const { slug = "" } = useParams<{ slug: string }>();
  const [searchParams] = useSearchParams();
  const [hotel, setHotel] = useState<PublicHotelData | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);

  const [checkIn, setCheckIn] = useState(() => searchParams.get("check_in") || "");
  const [checkOut, setCheckOut] = useState(() => searchParams.get("check_out") || "");
  const [adults, setAdults] = useState(() => Math.max(1, Number(searchParams.get("adults") || 2)));
  const [children, setChildren] = useState(() => Math.max(0, Number(searchParams.get("children") || 0)));

  const [availability, setAvailability] = useState<AvailabilityResponse | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [selectedRoom, setSelectedRoom] = useState<AvailableRoomOption | null>(null);

  const [leadOpen, setLeadOpen] = useState(false);
  const [leadInitialMsg, setLeadInitialMsg] = useState("");
  const [lightboxIdx, setLightboxIdx] = useState<number | null>(null);
  const roomsSectionRef = useRef<HTMLElement>(null);

  // B6 Dining table reservation state
  const [reserveRest, setReserveRest] = useState<PublicRestaurant | null>(null);
  const [tblDate, setTblDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [tblParty, setTblParty] = useState(2);
  const [tblSlots, setTblSlots] = useState<
    { time: string; seats_left: number; confirmation_mode: string }[]
  >([]);
  const [tblSelectedTime, setTblSelectedTime] = useState("");
  const [tblLoadingSlots, setTblLoadingSlots] = useState(false);
  const [tblSlotError, setTblSlotError] = useState<string | null>(null);
  const [tblName, setTblName] = useState("");
  const [tblEmail, setTblEmail] = useState("");
  const [tblPhone, setTblPhone] = useState("");
  const [tblNotes, setTblNotes] = useState("");
  const [tblConsent, setTblConsent] = useState(false);
  const [tblSubmitting, setTblSubmitting] = useState(false);
  const [tblResult, setTblResult] = useState<{
    code: string;
    status: string;
    restaurant_name: string;
    date: string;
    time: string;
    party_size: number;
    token?: string;
  } | null>(null);

  const loadTableSlots = useCallback(
    async (restId: string, dStr: string, pSize: number) => {
      setTblLoadingSlots(true);
      setTblSlotError(null);
      setTblSelectedTime("");
      try {
        const qs = new URLSearchParams({
          date: dStr,
          party_size: String(pSize),
          restaurant: restId,
        });
        const res = await fetch(
          `${API_URL}/public/hotels/${encodeURIComponent(slug)}/tables/availability?${qs.toString()}`,
        );
        const body = await res.json();
        if (!res.ok) throw new Error(body.detail || "Unable to load slots");
        const firstRest = (body.restaurants || [])[0];
        if (body.error) {
          setTblSlotError(body.error);
          setTblSlots([]);
        } else if (firstRest?.reason && (!firstRest.available_slots || firstRest.available_slots.length === 0)) {
          setTblSlotError(firstRest.reason);
          setTblSlots([]);
        } else {
          setTblSlots(firstRest?.available_slots || []);
        }
      } catch (err) {
        setTblSlotError(err instanceof Error ? err.message : "Failed to load dining slots");
        setTblSlots([]);
      } finally {
        setTblLoadingSlots(false);
      }
    },
    [slug],
  );

  async function submitPublicTableBooking(e: React.FormEvent) {
    e.preventDefault();
    if (!reserveRest || !tblSelectedTime || tblSubmitting) return;
    setTblSubmitting(true);
    setTblSlotError(null);
    try {
      const res = await fetch(`${API_URL}/public/hotels/${encodeURIComponent(slug)}/table-bookings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          restaurant_id: reserveRest.id,
          date: tblDate,
          time: tblSelectedTime,
          party_size: tblParty,
          name: tblName,
          email: tblEmail,
          phone: tblPhone,
          notes: tblNotes,
          consent: tblConsent,
          website: "",
          language: "en",
          source: "web",
        }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || "Could not reserve table");
      setTblResult(body);
    } catch (err) {
      setTblSlotError(err instanceof Error ? err.message : "Could not reserve table");
    } finally {
      setTblSubmitting(false);
    }
  }

  const runSearch = useCallback(
    async (ci: string, co: string, ad: number, ch: number) => {
      if (!ci || !co) {
        setSearchError("Please select check-in and check-out dates.");
        return;
      }
      setSearching(true);
      setSearchError(null);
      try {
        const params = new URLSearchParams({
          check_in: ci,
          check_out: co,
          adults: String(ad),
          children: String(ch),
        });
        const res = await fetch(
          `${API_URL}/public/hotels/${encodeURIComponent(slug)}/availability?${params.toString()}`,
        );
        if (!res.ok) {
          const body = (await res.json().catch(() => ({}))) as { detail?: string };
          throw new Error(body.detail || `Search failed (${res.status})`);
        }
        const data = (await res.json()) as AvailabilityResponse;
        setAvailability(data);
        roomsSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      } catch (err) {
        setSearchError(err instanceof Error ? err.message : "Unable to check availability");
      } finally {
        setSearching(false);
      }
    },
    [slug],
  );

  useEffect(() => {
    const ci = searchParams.get("check_in");
    const co = searchParams.get("check_out");
    if (ci && co && hotel) {
      void runSearch(
        ci,
        co,
        Math.max(1, Number(searchParams.get("adults") || 2)),
        Math.max(0, Number(searchParams.get("children") || 0)),
      );
    }
  }, [hotel, runSearch, searchParams]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setNotFound(false);

    fetch(`${API_URL}/public/hotels/${encodeURIComponent(slug)}`)
      .then(async (res) => {
        if (!res.ok) throw new Error(String(res.status));
        return (await res.json()) as PublicHotelData;
      })
      .then((data) => {
        if (!active) return;
        if (!data || typeof data.name !== "string") {
          setNotFound(true);
          return;
        }
        const normalized: PublicHotelData = {
          ...data,
          tagline: data.tagline || "",
          about: data.about || "",
          languages: Array.isArray(data.languages) ? data.languages : ["en", "ar", "hi", "ru"],
          gallery: Array.isArray(data.gallery) ? data.gallery : [],
          room_types: Array.isArray(data.room_types) ? data.room_types : [],
          restaurants: Array.isArray(data.restaurants) ? data.restaurants : [],
          info_entries: Array.isArray(data.info_entries) ? data.info_entries : [],
        };
        setHotel(normalized);
        document.title = `${normalized.name} · ${normalized.city || "Tamam"}`;
        const desc =
          normalized.tagline ||
          normalized.about.slice(0, 150) ||
          `${normalized.name} in ${normalized.city}`;
        upsertMeta("name", "description", desc);
        upsertMeta("property", "og:title", normalized.name);
        upsertMeta("property", "og:description", desc);
        if (normalized.hero_photo_id) {
          upsertMeta("property", "og:image", photoUrl(normalized.hero_photo_id, "large"));
        }
      })
      .catch(() => {
        if (!active) return;
        setNotFound(true);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [slug]);

  const galleryIds = useMemo(() => {
    if (!hotel) return [];
    const ids = (hotel.gallery ?? []).map((g) => g.id);
    if (hotel.hero_photo_id && !ids.includes(hotel.hero_photo_id)) {
      return [hotel.hero_photo_id, ...ids];
    }
    return ids;
  }, [hotel]);

  if (loading) {
    return (
      <div className="min-h-screen bg-navy-950 p-6 text-ivory">
        <div className="mx-auto max-w-6xl space-y-6">
          <Skeleton className="h-[52vh] w-full rounded-2xl" />
          <div className="grid gap-4 sm:grid-cols-3">
            <Skeleton className="h-64 w-full rounded-2xl" />
            <Skeleton className="h-64 w-full rounded-2xl" />
            <Skeleton className="h-64 w-full rounded-2xl" />
          </div>
        </div>
      </div>
    );
  }

  if (notFound || !hotel) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center bg-navy-950 p-6 text-center text-ivory">
        <h1 className="font-display text-4xl font-semibold">Property not available</h1>
        <p className="mt-2 max-w-md text-sm text-slate-300">
          This hotel page is either unpublished or unavailable right now.
        </p>
        <Link to="/" className="mt-6">
          <Button>Return to Tamam</Button>
        </Link>
      </main>
    );
  }

  const heroId = hotel.hero_photo_id || galleryIds[0] || null;
  const mapQuery = encodeURIComponent(
    [hotel.name, hotel.address, hotel.city, hotel.country].filter(Boolean).join(", "),
  );

  return (
    <div className="min-h-screen overflow-x-hidden bg-navy-950 text-ivory">
      {/* Top Floating Brand Bar */}
      <header className="pointer-events-none fixed inset-x-0 top-0 z-30">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6">
          <a
            href="#top"
            className="pointer-events-auto inline-flex items-baseline gap-2 rounded-full border border-gold-500/25 bg-navy-950/75 px-4 py-1.5 backdrop-blur-md"
          >
            <span className="font-display text-lg font-semibold text-ivory">{hotel.name}</span>
            {hotel.city && <span className="text-xs text-gold-300">{hotel.city}</span>}
          </a>
          <div className="pointer-events-auto flex items-center gap-2">
            <Button
              size="sm"
              onClick={() => {
                setLeadInitialMsg("");
                setLeadOpen(true);
              }}
            >
              Contact the team
            </Button>
          </div>
        </div>
      </header>

      {/* Full-bleed Hero with Gallery Trigger */}
      <section
        id="top"
        className="relative flex min-h-[68vh] w-full items-end overflow-hidden border-b border-gold-500/20 bg-navy-950"
      >
        {heroId ? (
          <img
            src={photoUrl(heroId, "large")}
            alt={hotel.name}
            onClick={() => setLightboxIdx(0)}
            className="absolute inset-0 h-full w-full cursor-pointer object-cover"
          />
        ) : (
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_top,#12204a_0%,#070d1f_70%)]" />
        )}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-navy-950 via-navy-950/55 to-navy-950/25" />

        <div className="relative z-10 mx-auto w-full max-w-6xl px-4 pb-10 pt-28 sm:px-6">
          <p className="text-xs font-semibold uppercase tracking-[0.22em] text-gold-300">
            {[hotel.city, hotel.country].filter(Boolean).join(" · ") || "Tamam Hospitality"}
          </p>
          <h1 className="mt-2 font-display text-4xl font-semibold tracking-tight text-ivory sm:text-6xl">
            {hotel.name}
          </h1>
          {hotel.tagline && (
            <p className="mt-3 max-w-2xl text-base text-slate-200 sm:text-lg">{hotel.tagline}</p>
          )}
          <div className="mt-5 flex flex-wrap items-center gap-3">
            {galleryIds.length > 0 && (
              <Button size="sm" variant="secondary" onClick={() => setLightboxIdx(0)}>
                <ImageIcon className="h-4 w-4" />
                <span>View gallery ({galleryIds.length})</span>
              </Button>
            )}
            <span className="inline-flex items-center gap-1.5 text-xs text-slate-300">
              <Clock className="h-3.5 w-3.5 text-gold-300" />
              Check-in {hotel.check_in_time} · Check-out {hotel.check_out_time}
            </span>
          </div>
        </div>
      </section>

      {/* Sticky Availability Search Bar */}
      {hotel.modules?.booking !== false && (
      <div className="sticky top-0 z-20 border-b border-gold-500/20 bg-navy-950/90 backdrop-blur-md">
        <div className="mx-auto grid max-w-6xl grid-cols-2 gap-2 px-4 py-3 sm:grid-cols-5 sm:items-end sm:gap-3 sm:px-6">
          <div>
            <label className="block text-[10px] font-semibold uppercase tracking-wider text-gold-300">
              Check-in
            </label>
            <input
              type="date"
              value={checkIn}
              onChange={(e) => setCheckIn(e.target.value)}
              className="mt-1 w-full rounded-xl border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
            />
          </div>
          <div>
            <label className="block text-[10px] font-semibold uppercase tracking-wider text-gold-300">
              Check-out
            </label>
            <input
              type="date"
              value={checkOut}
              onChange={(e) => setCheckOut(e.target.value)}
              className="mt-1 w-full rounded-xl border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
            />
          </div>
          <div>
            <label className="block text-[10px] font-semibold uppercase tracking-wider text-gold-300">
              Adults
            </label>
            <input
              type="number"
              min={1}
              max={12}
              value={adults}
              onChange={(e) => setAdults(Math.max(1, Number(e.target.value)))}
              className="mt-1 w-full rounded-xl border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
            />
          </div>
          <div>
            <label className="block text-[10px] font-semibold uppercase tracking-wider text-gold-300">
              Children
            </label>
            <input
              type="number"
              min={0}
              max={10}
              value={children}
              onChange={(e) => setChildren(Math.max(0, Number(e.target.value)))}
              className="mt-1 w-full rounded-xl border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
            />
          </div>
          <div className="col-span-2 flex items-center gap-2 sm:col-span-1">
            <Button
              size="sm"
              className="flex-1"
              disabled={searching}
              onClick={() => void runSearch(checkIn, checkOut, adults, children)}
            >
              {searching ? "Searching..." : "Search rooms"}
            </Button>
          </div>
        </div>
        {searchError && (
          <div className="mx-auto max-w-6xl px-4 pb-2.5 text-xs text-rose-300 sm:px-6">
            {searchError}
          </div>
        )}
      </div>
      )}

      <main className="mx-auto max-w-6xl space-y-14 px-4 py-12 sm:px-6">
        {/* About + Gallery Strip */}
        {(hotel.about || galleryIds.length > 1) && (
          <section className="space-y-6">
            {hotel.about && (
              <div className="max-w-3xl">
                <h2 className="font-display text-3xl font-semibold text-ivory">About the hotel</h2>
                <p className="mt-3 whitespace-pre-line text-sm leading-relaxed text-slate-300">
                  {hotel.about}
                </p>
              </div>
            )}
            {galleryIds.length > 1 && (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {galleryIds.slice(0, 8).map((id, i) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setLightboxIdx(i)}
                    className="overflow-hidden rounded-2xl border border-gold-500/20 bg-navy-900 text-left transition hover:border-gold-500/60"
                  >
                    <img
                      src={photoUrl(id, "thumb")}
                      alt={`${hotel.name} gallery ${i + 1}`}
                      loading="lazy"
                      className="h-36 w-full object-cover"
                    />
                  </button>
                ))}
              </div>
            )}
          </section>
        )}

        {/* Room Types / Live Availability Results */}
        {hotel.room_types.length > 0 && (
          <section ref={roomsSectionRef} className="space-y-5">
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div>
                <h2 className="font-display text-3xl font-semibold text-ivory">Rooms &amp; Suites</h2>
                <p className="mt-1 text-sm text-slate-400">
                  {availability
                    ? `Live availability for ${formatStayRange(availability.check_in, availability.check_out, availability.nights)}`
                    : `Select dates above to check live availability and hold a room for 15 minutes.`}
                </p>
              </div>
              {availability && (
                <button
                  type="button"
                  onClick={() => setAvailability(null)}
                  className="text-xs text-gold-300 hover:underline"
                >
                  Clear search
                </button>
              )}
            </div>
            <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {(availability ? availability.room_types : hotel.room_types).map((rt) => {
                const availItem = availability ? (rt as AvailabilityRoomResult) : null;
                const soldOut = availItem ? !availItem.available : false;
                const nightly = availItem ? availItem.nightly_rate : (rt as PublicRoomType).rate_per_night;
                return (
                  <Card
                    key={rt.id}
                    tone="dark"
                    className={`flex flex-col overflow-hidden p-0 ${soldOut ? "opacity-55" : ""}`}
                  >
                    <RoomPhotoCarousel photos={rt.photos} roomName={rt.name} />
                    <div className="flex flex-1 flex-col p-5">
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="font-display text-2xl font-semibold text-ivory">{rt.name}</h3>
                        {nightly > 0 && (
                          <span className="shrink-0 rounded-full border border-gold-500/40 bg-gold-500/15 px-3 py-1 font-mono text-xs font-semibold text-gold-300">
                            {availItem
                              ? `${availItem.currency} ${availItem.total.toLocaleString()} total`
                              : `from ${hotel.currency} ${nightly.toLocaleString()}`}
                          </span>
                        )}
                      </div>
                      <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-300">
                        <span className="inline-flex items-center gap-1">
                          <Users className="h-3.5 w-3.5 text-gold-300" />
                          Up to {rt.capacity} guests
                        </span>
                        {rt.bed && (
                          <span className="inline-flex items-center gap-1">
                            <BedDouble className="h-3.5 w-3.5 text-gold-300" />
                            {rt.bed}
                          </span>
                        )}
                        {availItem && availItem.available && availItem.free_count <= 3 && (
                          <Badge tone="warning">Only {availItem.free_count} left</Badge>
                        )}
                        {availItem && soldOut && (
                          <Badge tone="danger">
                            {availItem.fits_guests ? "Sold out" : `Max ${availItem.capacity} guests`}
                          </Badge>
                        )}
                      </div>
                      {rt.description && (
                        <p className="mt-3 text-xs leading-relaxed text-slate-300">{rt.description}</p>
                      )}
                      {availItem && availItem.available && (
                        <div className="mt-3 space-y-1 rounded-xl border border-gold-500/20 bg-navy-950/60 p-2.5 text-[11px] text-slate-300">
                          <div className="flex justify-between">
                            <span>
                              {availItem.currency} {availItem.nightly_rate.toLocaleString()} ×{" "}
                              {availItem.nights}n
                            </span>
                            <span className="font-mono">
                              {availItem.currency} {availItem.subtotal.toLocaleString()}
                            </span>
                          </div>
                          {availItem.tax_lines.map((t) => (
                            <div key={t.name} className="flex justify-between text-slate-400">
                              <span>
                                {t.name} ({t.percent}%)
                              </span>
                              <span className="font-mono">
                                {availItem.currency} {t.amount.toLocaleString()}
                              </span>
                            </div>
                          ))}
                          {availItem.per_night_fee && (
                            <div className="flex justify-between text-slate-400">
                              <span>{availItem.per_night_fee.name}</span>
                              <span className="font-mono">
                                {availItem.currency}{" "}
                                {availItem.per_night_fee.total_amount.toLocaleString()}
                              </span>
                            </div>
                          )}
                        </div>
                      )}
                      {rt.amenities.length > 0 && (
                        <div className="mt-3 flex flex-wrap gap-1.5">
                          {rt.amenities.slice(0, 6).map((a) => (
                            <Badge key={a} tone="neutral">
                              {a}
                            </Badge>
                          ))}
                        </div>
                      )}
                      <div className="mt-auto pt-4">
                        {availItem ? (
                          <Button
                            size="sm"
                            disabled={soldOut}
                            className="w-full"
                            onClick={() => setSelectedRoom(availItem)}
                          >
                            {soldOut
                              ? availItem.fits_guests
                                ? "Sold out"
                                : "Exceeds capacity"
                              : `Hold room (${availability?.hold_minutes ?? 15} min)`}
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="secondary"
                            className="w-full"
                            onClick={() => {
                              setLeadInitialMsg(`Enquiry regarding ${rt.name}`);
                              setLeadOpen(true);
                            }}
                          >
                            Enquire about {rt.name}
                          </Button>
                        )}
                      </div>
                    </div>
                  </Card>
                );
              })}
            </div>
          </section>
        )}

        {/* Dining */}
        {hotel.restaurants.length > 0 && (
          <section className="space-y-5">
            <h2 className="font-display text-3xl font-semibold text-ivory">Dining</h2>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {hotel.restaurants.map((rest) => (
                <Card key={rest.id} tone="dark" className="flex flex-col justify-between p-5">
                  <div>
                    <div className="flex items-center gap-2 text-gold-300">
                      <Utensils className="h-4 w-4" />
                      <span className="text-xs font-semibold uppercase tracking-wider">
                        {rest.cuisine || "Restaurant"}
                      </span>
                    </div>
                    <h3 className="mt-2 font-display text-2xl font-semibold text-ivory">{rest.name}</h3>
                    <p className="mt-2 text-xs text-slate-300">{summarizeHours(rest.opening_hours)}</p>
                  </div>
                  {hotel.modules?.tables !== false && (
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    className="mt-4 w-full"
                    onClick={() => {
                      setReserveRest(rest);
                      setTblResult(null);
                      void loadTableSlots(rest.id, tblDate, tblParty);
                    }}
                  >
                    Reserve a table
                  </Button>
                  )}
                </Card>
              ))}
            </div>

            {reserveRest && (
              <Card tone="dark" className="space-y-4 border border-gold-500/40 p-6">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xs uppercase tracking-wider text-gold-300">Reserve a table</p>
                    <h3 className="font-display text-2xl font-semibold text-ivory">{reserveRest.name}</h3>
                  </div>
                  <Button type="button" size="sm" variant="secondary" onClick={() => setReserveRest(null)}>
                    Close
                  </Button>
                </div>

                {tblResult ? (
                  <div className="space-y-2 rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4 text-sm text-emerald-200">
                    <div className="font-semibold">
                      {tblResult.status === "confirmed"
                        ? "Your table is confirmed!"
                        : "Request received — the restaurant will confirm shortly."}
                    </div>
                    <div>
                      Code: <span className="font-mono font-bold">{tblResult.code}</span> · {tblResult.date} at{" "}
                      {tblResult.time} ({tblResult.party_size} guests)
                    </div>
                    {tblResult.token && (
                      <Link
                        to={`/t/${tblResult.token}`}
                        className="inline-block text-xs font-semibold text-gold-300 underline"
                      >
                        Manage or cancel reservation
                      </Link>
                    )}
                  </div>
                ) : (
                  <>
                    <div className="flex flex-wrap items-end gap-3">
                      <label className="text-xs text-slate-300">
                        Date
                        <input
                          type="date"
                          value={tblDate}
                          onChange={(e) => {
                            setTblDate(e.target.value);
                            void loadTableSlots(reserveRest.id, e.target.value, tblParty);
                          }}
                          className="mt-1 block rounded-lg border border-gold-500/30 bg-navy-950 px-3 py-2 text-xs text-ivory"
                        />
                      </label>
                      <label className="text-xs text-slate-300">
                        Party size
                        <input
                          type="number"
                          min={1}
                          max={20}
                          value={tblParty}
                          onChange={(e) => {
                            const val = Math.max(1, Number(e.target.value) || 2);
                            setTblParty(val);
                            void loadTableSlots(reserveRest.id, tblDate, val);
                          }}
                          className="mt-1 block w-24 rounded-lg border border-gold-500/30 bg-navy-950 px-3 py-2 text-xs text-ivory"
                        />
                      </label>
                    </div>

                    {tblLoadingSlots ? (
                      <p className="text-xs text-slate-400">Checking available tables...</p>
                    ) : tblSlotError ? (
                      <p className="text-xs text-amber-300">{tblSlotError}</p>
                    ) : tblSlots.length === 0 ? (
                      <p className="text-xs text-slate-400">No slots available for this date and party size.</p>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        {tblSlots.map((s) => (
                          <button
                            key={s.time}
                            type="button"
                            onClick={() => setTblSelectedTime(s.time)}
                            className={`rounded-xl border px-3 py-2 text-xs transition ${
                              tblSelectedTime === s.time
                                ? "border-gold-400 bg-gold-500 font-semibold text-navy-950"
                                : "border-gold-500/30 bg-navy-950 text-ivory hover:border-gold-400"
                            }`}
                          >
                            {s.time} · {s.confirmation_mode === "confirmed instantly" ? "Instant" : "Request"}
                          </button>
                        ))}
                      </div>
                    )}

                    {tblSelectedTime && (
                      <form onSubmit={(e) => void submitPublicTableBooking(e)} className="grid gap-3 pt-2 sm:grid-cols-2">
                        <input
                          type="text"
                          required
                          minLength={2}
                          value={tblName}
                          onChange={(e) => setTblName(e.target.value)}
                          placeholder="Full name *"
                          className="rounded-lg border border-gold-500/30 bg-navy-950 px-3 py-2 text-xs text-ivory"
                        />
                        <input
                          type="email"
                          required
                          value={tblEmail}
                          onChange={(e) => setTblEmail(e.target.value)}
                          placeholder="Email address *"
                          className="rounded-lg border border-gold-500/30 bg-navy-950 px-3 py-2 text-xs text-ivory"
                        />
                        <input
                          type="tel"
                          required
                          minLength={5}
                          value={tblPhone}
                          onChange={(e) => setTblPhone(e.target.value)}
                          placeholder="Phone number *"
                          className="rounded-lg border border-gold-500/30 bg-navy-950 px-3 py-2 text-xs text-ivory"
                        />
                        <input
                          type="text"
                          value={tblNotes}
                          onChange={(e) => setTblNotes(e.target.value)}
                          placeholder="Allergies / occasion (optional)"
                          className="rounded-lg border border-gold-500/30 bg-navy-950 px-3 py-2 text-xs text-ivory"
                        />
                        <label className="sm:col-span-2 flex items-center gap-2 text-xs text-slate-300">
                          <input
                            type="checkbox"
                            required
                            checked={tblConsent}
                            onChange={(e) => setTblConsent(e.target.checked)}
                          />
                          <span>I consent to share my details for this table reservation.</span>
                        </label>
                        <div className="sm:col-span-2">
                          <Button type="submit" disabled={tblSubmitting}>
                            {tblSubmitting ? "Reserving..." : `Confirm table at ${tblSelectedTime}`}
                          </Button>
                        </div>
                      </form>
                    )}
                  </>
                )}
              </Card>
            )}
          </section>
        )}

        {/* Public Hotel Info / FAQs */}
        {hotel.info_entries.length > 0 && (
          <section className="space-y-5">
            <h2 className="font-display text-3xl font-semibold text-ivory">Hotel Information</h2>
            <div className="grid gap-4 sm:grid-cols-2">
              {hotel.info_entries.map((info) => (
                <Card key={info.id} tone="dark" className="p-5">
                  <h3 className="font-display text-xl font-semibold text-gold-300">{info.title}</h3>
                  <p className="mt-2 text-xs leading-relaxed text-slate-300">{info.text}</p>
                </Card>
              ))}
            </div>
          </section>
        )}

        {/* Address & Map Link */}
        <section className="rounded-2xl border border-gold-500/20 bg-navy-900/70 p-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-gold-300">
                <MapPin className="h-4 w-4" />
                <span className="text-xs font-semibold uppercase tracking-wider">Location</span>
              </div>
              <div className="font-display text-2xl font-semibold text-ivory">{hotel.name}</div>
              <p className="text-xs text-slate-300">
                {[hotel.address, hotel.city, hotel.country].filter(Boolean).join(", ") ||
                  hotel.city ||
                  "Address available on request"}
              </p>
            </div>
            <a
              href={`https://www.google.com/maps/search/?api=1&query=${mapQuery}`}
              target="_blank"
              rel="noreferrer"
            >
              <Button size="sm" variant="secondary">
                <span>Open in Maps</span>
                <ExternalLink className="h-3.5 w-3.5" />
              </Button>
            </a>
          </div>
        </section>
      </main>

      <footer className="border-t border-gold-500/20 bg-navy-950 px-4 py-8 text-xs text-slate-400 sm:px-6">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3">
          <span>
            {hotel.name} · Powered by <Link to="/" className="text-gold-300 hover:underline">Tamam</Link> · Demo hotel · synthetic data
          </span>
          <Link to={`/h/${hotel.slug}/login`} className="text-gold-300 hover:underline">
            Guest &amp; Team Sign in
          </Link>
        </div>
      </footer>

      {/* Gallery Lightbox */}
      {lightboxIdx !== null && galleryIds.length > 0 && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Photo gallery"
          className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/95 p-4"
          onClick={() => setLightboxIdx(null)}
        >
          <button
            type="button"
            aria-label="Close gallery"
            onClick={() => setLightboxIdx(null)}
            className="absolute right-4 top-4 rounded-full bg-white/10 p-2 text-ivory hover:bg-white/20"
          >
            <X className="h-5 w-5" />
          </button>
          <div className="relative flex max-h-[85vh] max-w-5xl items-center" onClick={(e) => e.stopPropagation()}>
            {galleryIds.length > 1 && (
              <button
                type="button"
                aria-label="Previous photo"
                onClick={() =>
                  setLightboxIdx((prev) =>
                    prev === null ? 0 : (prev - 1 + galleryIds.length) % galleryIds.length,
                  )
                }
                className="mr-2 rounded-full bg-white/10 p-2 text-ivory hover:bg-white/20"
              >
                <ChevronLeft className="h-5 w-5" />
              </button>
            )}
            <img
              src={photoUrl(galleryIds[lightboxIdx], "large")}
              alt={`${hotel.name} gallery ${lightboxIdx + 1}`}
              className="max-h-[82vh] max-w-full rounded-2xl object-contain"
            />
            {galleryIds.length > 1 && (
              <button
                type="button"
                aria-label="Next photo"
                onClick={() =>
                  setLightboxIdx((prev) => (prev === null ? 0 : (prev + 1) % galleryIds.length))
                }
                className="ml-2 rounded-full bg-white/10 p-2 text-ivory hover:bg-white/20"
              >
                <ChevronRight className="h-5 w-5" />
              </button>
            )}
          </div>
        </div>
      )}

      <BookingCheckoutModal
        open={Boolean(selectedRoom)}
        onClose={() => setSelectedRoom(null)}
        slug={hotel.slug}
        hotelName={hotel.name}
        room={selectedRoom}
        checkIn={availability?.check_in || checkIn}
        checkOut={availability?.check_out || checkOut}
        adults={availability?.adults || adults}
        children={availability?.children || children}
        policyText={availability?.cancellation_policy_text || ""}
        holdMinutes={availability?.hold_minutes || 15}
      />

      {hotel.modules?.leads_concierge !== false && (
      <>
      <LeadEnquiryModal
        open={leadOpen}
        onClose={() => setLeadOpen(false)}
        slug={hotel.slug}
        hotelName={hotel.name}
        initialCheckIn={checkIn}
        initialCheckOut={checkOut}
        initialGuests={adults + children}
        initialMessage={leadInitialMsg}
      />

      <AskTamamWidget
        slug={hotel.slug}
        hotelName={hotel.name}
        languages={hotel.languages}
        voiceEnabled={Boolean(hotel.modules?.voice)}
        onOpenLeadForm={() => {
          setLeadInitialMsg("");
          setLeadOpen(true);
        }}
      />
      </>
      )}
    </div>
  );
}

import { ArrowLeft, ArrowRight, ExternalLink, ImagePlus, Star, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Badge, Button, Card, EmptyState, Input, Toast } from "../ui";
import { API_URL, ApiError, apiRequest, getStoredToken } from "../../lib/api";

interface GalleryPhoto {
  id: string;
  filename: string;
  order: number;
  sizes?: Record<string, number>;
}

interface PublicPageSettings {
  published: boolean;
  tagline: string;
  about: string;
  hero_photo_id: string | null;
  daily_ai_budget: number;
  gallery: GalleryPhoto[];
}

/**
 * Auth-backed thumbnail preview for manager gallery (works even before publishing).
 */
function ManagerPhotoThumb({ photoId, alt }: { photoId: string; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    const token = getStoredToken();
    fetch(`${API_URL}/manager/public-page/photos/${photoId}?size=thumb`, {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!active || !blob) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      })
      .catch(() => {});

    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [photoId]);

  if (!src) {
    return (
      <div className="flex h-28 w-full items-center justify-center rounded-xl bg-navy-950/60 text-xs text-muted">
        Loading...
      </div>
    );
  }
  return <img src={src} alt={alt} className="h-28 w-full rounded-xl object-cover" />;
}

/**
 * Manager tab for configuring the hotel's public page, hero, 12-photo WebP gallery, and AI budget.
 */
export function PublicPageTab() {
  const [hotelSlug, setHotelSlug] = useState("");
  const [data, setData] = useState<PublicPageSettings | null>(null);
  const [published, setPublished] = useState(false);
  const [tagline, setTagline] = useState("");
  const [about, setAbout] = useState("");
  const [heroPhotoId, setHeroPhotoId] = useState<string | null>(null);
  const [dailyBudget, setDailyBudget] = useState(300);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [res, prof] = await Promise.all([
        apiRequest<PublicPageSettings>("/manager/public-page"),
        apiRequest<{ slug?: string }>("/manager/hotel-setup/profile"),
      ]);
      setHotelSlug(prof.slug || "");
      setData(res);
      setPublished(res.published);
      setTagline(res.tagline);
      setAbout(res.about);
      setHeroPhotoId(res.hero_photo_id);
      setDailyBudget(res.daily_ai_budget || 300);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load public page settings");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const res = await apiRequest<PublicPageSettings>("/manager/public-page", {
        method: "PUT",
        body: JSON.stringify({
          published,
          tagline,
          about,
          hero_photo_id: heroPhotoId,
          daily_ai_budget: Number(dailyBudget) || 300,
        }),
      });
      setData(res);
      setToast("Public page settings saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  }

  async function handleUpload(file: File | null) {
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await apiRequest<PublicPageSettings>("/manager/public-page/photos", {
        method: "POST",
        body: form,
      });
      setData(res);
      setHeroPhotoId(res.hero_photo_id);
      setToast("Photo resized to 3 WebP sizes and added to gallery.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Photo upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function handleMove(index: number, direction: -1 | 1) {
    if (!data) return;
    const target = index + direction;
    if (target < 0 || target >= data.gallery.length) return;
    const next = [...data.gallery];
    const [item] = next.splice(index, 1);
    next.splice(target, 0, item);
    try {
      const res = await apiRequest<PublicPageSettings>("/manager/public-page/photos/reorder", {
        method: "PUT",
        body: JSON.stringify({ photo_ids: next.map((p) => p.id) }),
      });
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reorder failed");
    }
  }

  async function handleDeletePhoto(photoId: string) {
    try {
      const res = await apiRequest<PublicPageSettings>(`/manager/public-page/photos/${photoId}`, {
        method: "DELETE",
      });
      setData(res);
      setHeroPhotoId(res.hero_photo_id);
      setToast("Photo removed.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed");
    }
  }

  const previewPath = hotelSlug ? `/h/${hotelSlug}` : null;

  return (
    <div className="space-y-6">
      {toast && <Toast message={toast} />}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-semibold text-navy-950">Public Page</h1>
          <p className="mt-1 text-sm text-muted">
            Publish your hotel landing page, gallery (WebP), and Ask Tamam AI budget.
          </p>
        </div>
        {previewPath && (
          <a href={previewPath} target="_blank" rel="noreferrer">
            <Button variant="secondary" size="sm">
              <span>Preview public page</span>
              <ExternalLink className="h-3.5 w-3.5" />
            </Button>
          </a>
        )}
      </div>

      {error && (
        <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      {loading ? (
        <Card>Loading public page settings...</Card>
      ) : (
        <>
          <Card>
            <form onSubmit={(e) => void handleSave(e)} className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-sand/50 px-4 py-3">
                <div>
                  <div className="text-sm font-semibold text-navy-950">Publish public hotel page</div>
                  <div className="text-xs text-muted">
                    When off, /h/{hotelSlug || "slug"} and its public API return 404.
                  </div>
                </div>
                <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold">
                  <input
                    type="checkbox"
                    checked={published}
                    onChange={(e) => setPublished(e.target.checked)}
                    className="h-4 w-4 accent-gold-500"
                  />
                  <Badge tone={published ? "success" : "neutral"}>
                    {published ? "Published" : "Unpublished"}
                  </Badge>
                </label>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  label="Tagline"
                  value={tagline}
                  onChange={(e) => setTagline(e.target.value)}
                  maxLength={160}
                  placeholder="Gulf hospitality on the Palm waterfront"
                />
                <Input
                  label="Daily AI concierge budget (calls/day)"
                  type="number"
                  min={1}
                  max={5000}
                  value={dailyBudget}
                  onChange={(e) => setDailyBudget(Number(e.target.value))}
                />
              </div>

              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-muted">About text</label>
                <textarea
                  rows={4}
                  maxLength={2500}
                  value={about}
                  onChange={(e) => setAbout(e.target.value)}
                  placeholder="Describe your hotel, waterfront location, dining, and signature service..."
                  className="w-full rounded-xl border border-line bg-white px-3.5 py-2.5 text-sm text-ink focus:border-gold-500 focus:outline-none"
                />
              </div>

              <div className="flex justify-end">
                <Button type="submit" disabled={saving}>
                  {saving ? "Saving..." : "Save public settings"}
                </Button>
              </div>
            </form>
          </Card>

          <Card>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-display text-xl font-semibold text-navy-950">
                  Hero &amp; Gallery ({data?.gallery.length ?? 0} / 12)
                </h2>
                <p className="text-xs text-muted">
                  Each photo is converted to WebP in 3 sizes (thumb, medium, large, ≤200KB each).
                </p>
              </div>
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-full border border-gold-500/60 px-4 py-2 text-xs font-semibold text-gold-300 transition hover:bg-gold-500/10">
                {uploading ? <Upload className="h-3.5 w-3.5 animate-pulse" /> : <ImagePlus className="h-3.5 w-3.5" />}
                <span>{uploading ? "Uploading..." : "Upload photo"}</span>
                <input
                  type="file"
                  accept="image/*"
                  disabled={uploading || (data?.gallery.length ?? 0) >= 12}
                  onChange={(e) => {
                    const f = e.target.files?.[0] ?? null;
                    e.target.value = "";
                    void handleUpload(f);
                  }}
                  className="hidden"
                />
              </label>
            </div>

            {!data?.gallery.length ? (
              <div className="mt-4">
                <EmptyState
                  title="No gallery photos yet"
                  description="Upload up to 12 photos. The public page shows an elegant royal fallback until photos are added."
                />
              </div>
            ) : (
              <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {data.gallery.map((photo, idx) => {
                  const isHero = heroPhotoId === photo.id;
                  return (
                    <div
                      key={photo.id}
                      className={`rounded-2xl border p-2.5 ${
                        isHero ? "border-gold-500 bg-gold-500/10" : "border-line"
                      }`}
                    >
                      <ManagerPhotoThumb photoId={photo.id} alt={photo.filename} />
                      <div className="mt-2 flex items-center justify-between gap-1">
                        <button
                          type="button"
                          onClick={() => setHeroPhotoId(photo.id)}
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                            isHero ? "bg-gold-500 text-navy-950" : "text-muted hover:text-gold-300"
                          }`}
                        >
                          <Star className="h-3 w-3" />
                          <span>{isHero ? "Hero" : "Set hero"}</span>
                        </button>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            aria-label="Move left"
                            disabled={idx === 0}
                            onClick={() => void handleMove(idx, -1)}
                            className="rounded-full p-1 text-muted hover:bg-white/10 disabled:opacity-30"
                          >
                            <ArrowLeft className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            aria-label="Move right"
                            disabled={idx === data.gallery.length - 1}
                            onClick={() => void handleMove(idx, 1)}
                            className="rounded-full p-1 text-muted hover:bg-white/10 disabled:opacity-30"
                          >
                            <ArrowRight className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            aria-label="Delete photo"
                            onClick={() => void handleDeletePhoto(photo.id)}
                            className="rounded-full p-1 text-danger hover:bg-danger/10"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

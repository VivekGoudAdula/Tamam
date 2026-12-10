import { ArrowRight, Building2, MapPin } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, Skeleton } from "../components/ui";
import { API_URL } from "../lib/api";

interface PublicHotelSummary {
  slug: string;
  name: string;
  tagline: string;
  city: string;
  country: string;
  currency: string;
  hero_photo_id: string | null;
  min_rate: number | null;
  room_types_count: number;
}

/**
 * Public directory page listing all active and published hotels (/hotels).
 */
export function PublicHotelsPage() {
  const [hotels, setHotels] = useState<PublicHotelSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    document.title = "Browse Hotels — Tamam";
    let active = true;
    fetch(`${API_URL}/public/hotels`)
      .then(async (res) => {
        if (!res.ok) throw new Error("Failed to load hotels");
        const data = await res.json();
        if (active) setHotels(Array.isArray(data.hotels) ? data.hotels : []);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Could not load hotels");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="min-h-screen bg-navy-950 text-pearl">
      <header className="border-b border-gold-500/20 bg-navy-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6">
          <Link to="/" className="flex items-baseline gap-2">
            <span className="font-display text-2xl font-semibold tracking-tight text-pearl">
              Tamam
            </span>
            <span className="font-arabic text-base text-gold-400">تمام</span>
          </Link>
          <div className="flex items-center gap-3">
            <Link to="/login">
              <Button size="sm">Sign in</Button>
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-10 sm:px-6 sm:py-14">
        <div className="mb-8 max-w-2xl">
          <p className="text-xs font-semibold uppercase tracking-[0.22em] text-gold-400">
            Published properties
          </p>
          <h1 className="mt-2 font-display text-3xl font-semibold tracking-tight text-pearl sm:text-4xl">
            Browse hotels
          </h1>
          <p className="mt-2 text-sm text-pearl/70">
            Explore participating properties, check live room availability, or ask each hotel&apos;s
            AI concierge before you book.
          </p>
        </div>

        {loading && (
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Card key={i} className="overflow-hidden border-gold-500/20 bg-navy-900/70 p-0">
                <Skeleton className="h-48 w-full rounded-none" />
                <div className="space-y-3 p-5">
                  <Skeleton className="h-6 w-2/3" />
                  <Skeleton className="h-4 w-1/2" />
                  <Skeleton className="h-4 w-full" />
                </div>
              </Card>
            ))}
          </div>
        )}

        {!loading && error && (
          <Card className="border-gold-500/20 bg-navy-900/70 p-8 text-center">
            <p className="text-sm text-rose-300">{error}</p>
          </Card>
        )}

        {!loading && !error && hotels.length === 0 && (
          <Card className="border-gold-500/20 bg-navy-900/70 p-10 text-center">
            <Building2 className="mx-auto h-10 w-10 text-gold-400/60" />
            <h2 className="mt-3 font-display text-xl font-semibold text-pearl">
              No published hotels yet
            </h2>
            <p className="mt-1 text-sm text-pearl/65">
              Hotels will appear here as soon as their manager publishes their public page.
            </p>
          </Card>
        )}

        {!loading && !error && hotels.length > 0 && (
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {hotels.map((hotel) => {
              const location = [hotel.city, hotel.country].filter(Boolean).join(", ");
              return (
                <Link
                  key={hotel.slug}
                  to={`/h/${hotel.slug}`}
                  className="group block focus:outline-none"
                >
                  <Card className="flex h-full flex-col overflow-hidden border border-gold-500/20 bg-navy-900/70 p-0 transition-all duration-200 group-hover:border-gold-400/60 group-hover:shadow-[0_0_24px_rgba(212,175,55,0.12)]">
                    <div className="relative h-48 w-full overflow-hidden bg-navy-950">
                      {hotel.hero_photo_id ? (
                        <img
                          src={`${API_URL}/public/photos/${hotel.hero_photo_id}?size=medium`}
                          alt={hotel.name}
                          loading="lazy"
                          className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
                        />
                      ) : (
                        <div className="flex h-full w-full items-center justify-center bg-gradient-to-br from-navy-900 via-navy-950 to-navy-900">
                          <Building2 className="h-10 w-10 text-gold-400/50" />
                        </div>
                      )}
                    </div>

                    <div className="flex flex-1 flex-col justify-between p-5">
                      <div>
                        <h2 className="font-display text-xl font-semibold text-pearl group-hover:text-gold-300">
                          {hotel.name}
                        </h2>
                        {location && (
                          <p className="mt-1 flex items-center gap-1.5 text-xs text-pearl/65">
                            <MapPin className="h-3.5 w-3.5 text-gold-400/80" />
                            <span>{location}</span>
                          </p>
                        )}
                        {hotel.tagline && (
                          <p className="mt-2.5 line-clamp-2 text-sm text-pearl/80">
                            {hotel.tagline}
                          </p>
                        )}
                      </div>

                      <div className="mt-5 flex items-center justify-between border-t border-gold-500/15 pt-3.5 text-xs">
                        <span className="font-medium text-gold-300">
                          {hotel.min_rate != null
                            ? `From ${hotel.currency} ${hotel.min_rate.toLocaleString()} / night`
                            : `${hotel.room_types_count} room ${hotel.room_types_count === 1 ? "type" : "types"}`}
                        </span>
                        <span className="inline-flex items-center gap-1 font-medium text-pearl/85 group-hover:text-gold-300">
                          View hotel
                          <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                        </span>
                      </div>
                    </div>
                  </Card>
                </Link>
              );
            })}
          </div>
        )}
      </main>

      <footer className="border-t border-gold-500/20 px-4 py-6 text-center text-xs text-pearl/55 sm:px-6">
        Demo hotel · synthetic data
      </footer>
    </div>
  );
}

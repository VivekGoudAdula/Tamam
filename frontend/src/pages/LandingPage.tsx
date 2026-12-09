import {
  ArrowRight,
  BellRing,
  CheckCircle2,
  RefreshCw,
} from "lucide-react";
import { Suspense, lazy, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { getHomePathForRole } from "../types/auth";

const LandingSections = lazy(() => import("../components/landing/LandingSections"));

const STORY_STEPS = [
  {
    id: "guest",
    label: "1. Guest in Arabic",
    caption: "Guest sends a 3-part request in Arabic from Room 412.",
  },
  {
    id: "tasks",
    label: "2. 3 tasks created",
    caption: "Tamam splits the request across Engineering, Housekeeping, and F&B.",
  },
  {
    id: "staff",
    label: "3. Staff in Hindi",
    caption: "Technician receives his task auto-translated into Hindi with room & SLA.",
  },
  {
    id: "reminder",
    label: "4. SLA reminder",
    caption: "No acknowledgement yet — Tamam sends a gentle SLA reminder.",
  },
  {
    id: "reassign",
    label: "5. Auto-reassign",
    caption: "Still silent — Tamam reassigns to an available on-shift colleague.",
  },
  {
    id: "verified",
    label: "6. Verified",
    caption: "Task completed and confirmed by the guest: Verified.",
  },
] as const;

const LANGUAGES = [
  "العربية",
  "English",
  "हिन्दी",
  "Русский",
  "اردو",
  "Tagalog",
  "മലയാളം",
];

const TAMAM_WORDS = [
  { word: "تمام", lang: "ar", isRtl: true },
  { word: "done", lang: "en", isRtl: false },
  { word: "हो गया", lang: "hi", isRtl: false },
  { word: "готово", lang: "ru", isRtl: false },
  { word: "مکمل", lang: "ur", isRtl: true },
  { word: "ayos na", lang: "tl", isRtl: false },
  { word: "ശരിയായി", lang: "ml", isRtl: false },
] as const;

/**
 * Public landing page for Tamam with royal Gulf hero, glassmorphism mock,
 * scripted story illustration, language marquee, and demo role picker.
 */
export function LandingPage() {
  const { slug } = useParams<{ slug?: string }>();
  const { user } = useAuth();
  const navigate = useNavigate();

  const [scrolled, setScrolled] = useState(false);
  const [storyStep, setStoryStep] = useState(0);
  const [storyPaused, setStoryPaused] = useState(false);
  const [tamamIndex, setTamamIndex] = useState(0);
  const loginPath = slug ? `/h/${slug}/login` : "/login";
  const currentTamam = TAMAM_WORDS[tamamIndex];

  useEffect(() => {
    let lastY = window.scrollY;
    function onScroll() {
      const y = window.scrollY;
      if (y <= 12) {
        setScrolled(false);
      } else if (y > lastY + 4) {
        setScrolled(true);
      } else if (y < lastY - 4) {
        setScrolled(false);
      }
      lastY = y;
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const interval = window.setInterval(
      () => {
        setTamamIndex((prev) => (prev + 1) % TAMAM_WORDS.length);
      },
      reducedMotion ? 4500 : 2200,
    );
    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    if (storyPaused) {
      return;
    }
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const interval = window.setInterval(
      () => {
        setStoryStep((prev) => (prev + 1) % STORY_STEPS.length);
      },
      reducedMotion ? 5000 : 2800,
    );
    return () => window.clearInterval(interval);
  }, [storyPaused]);

  return (
    <div className="min-h-screen bg-navy-950 text-ivory">
      {/* Floating Transparent Nav */}
      <header className="pointer-events-none fixed inset-x-0 top-0 z-40 overflow-hidden">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-5">
          <Link
            to="/"
            aria-hidden={scrolled}
            className={`flex items-baseline gap-2.5 drop-shadow-[0_2px_10px_rgba(7,12,24,0.85)] transition-all duration-300 ${scrolled
              ? "pointer-events-none -translate-x-12 opacity-0"
              : "pointer-events-auto translate-x-0 opacity-100"
              }`}
          >
            <span className="font-display text-2xl font-semibold tracking-tight text-ivory">
              Tamam
            </span>
            <span lang="ar" dir="rtl" className="font-arabic text-base text-gold-300">
              تمام
            </span>
          </Link>

          <nav
            aria-hidden={scrolled}
            className={`hidden items-center gap-6 text-xs font-medium text-slate-300 transition-all duration-300 sm:flex ${scrolled
              ? "pointer-events-none -translate-y-6 opacity-0"
              : "pointer-events-auto translate-y-0 opacity-100"
              }`}
          >
            <a href="#story-demo" className="transition hover:text-gold-300">
              Story
            </a>
            <a href="#how-it-works" className="transition hover:text-gold-300">
              How it works
            </a>
            <a href="#capabilities" className="transition hover:text-gold-300">
              Capabilities
            </a>
            <a href="#trust" className="transition hover:text-gold-300">
              Trust
            </a>
          </nav>

          <div
            aria-hidden={scrolled}
            className={`flex items-center gap-2.5 drop-shadow-[0_2px_10px_rgba(7,12,24,0.85)] transition-all duration-300 ${scrolled
              ? "pointer-events-none translate-x-12 opacity-0"
              : "pointer-events-auto translate-x-0 opacity-100"
              }`}
          >
            {user ? (
              <Link to={getHomePathForRole(user.role)}>
                <Button size="sm">Open app</Button>
              </Link>
            ) : (
              <Link to={loginPath}>
                <Button size="sm">Sign in</Button>
              </Link>
            )}
          </div>
        </div>
      </header>

      {/* Hero Section: full-bleed /bg.png behind upper-centered hero content, full viewport height */}
      <div
        className="relative flex w-full items-start justify-center overflow-hidden border-b border-gold-500/20 bg-navy-950"
        style={{ height: "100svh", minHeight: "520px" }}
      >
        <img
          src="/bg.png"
          alt="Tamam luxury hotel skyline"
          className="pointer-events-none absolute inset-x-0 bottom-0 z-0 h-auto max-h-full w-full object-contain object-bottom"
        />

        <section className="relative z-10 mx-auto flex w-full max-w-6xl flex-col items-center justify-center px-6 pt-[clamp(6rem,22vh,13rem)] text-center">
          <p className="text-[clamp(10px,1vw,12px)] font-semibold uppercase tracking-[0.22em] text-gold-300">
            Your hotel operations agent
          </p>
          <h1 className="mt-0.5 font-display text-[clamp(2.25rem,5.4vw,5.25rem)] font-semibold leading-[1.15] tracking-tight text-ivory">
            Every request,{" "}
            <span
              key={currentTamam.lang}
              lang={currentTamam.lang}
              style={{
                backgroundImage: "linear-gradient(90deg, #E4CB8A 0%, #C9A24B 50%, #E4CB8A 100%)",
                WebkitBackgroundClip: "text",
                color: "transparent",
              }}
              className={`inline-block animate-slide-in px-1 py-2 -my-2 leading-[1.25] bg-gradient-to-r from-gold-300 via-gold-500 to-gold-300 bg-clip-text text-transparent ${currentTamam.isRtl ? "font-arabic" : ""
                } ${currentTamam.lang === "ml" ? "text-[0.62em]" : ""}`}
            >
              {currentTamam.word}
            </span>
            <span className="text-gold-400">.</span>
          </h1>
          <p className="mt-3 max-w-[54ch] text-[clamp(13px,1.2vw,16px)] leading-relaxed text-slate-300">
            The AI operations agent for hotels. It doesn&apos;t just take a request. It follows
            it across departments and languages until it&apos;s done.
          </p>

          <div className="mt-10 flex flex-wrap items-center justify-center gap-3">
            {user ? (
              <Link to={getHomePathForRole(user.role)}>
                <Button size="lg">
                  <span>Open app</span>
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
            ) : (
              <Link to={loginPath}>
                <Button size="lg">
                  <span>Sign in</span>
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
            )}
            <a href="#how-it-works">
              <Button variant="secondary" size="lg" className="text-gold-300">
                See how it works
              </Button>
            </a>
            <Link to="/h/al-noor-grand-dubai">
              <Button variant="secondary" size="lg" className="text-gold-300">
                See a hotel page
              </Button>
            </Link>
          </div>
        </section>
      </div>

      {/* Language Marquee Strip */}
      <div className="overflow-hidden border-b border-gold-500/20 bg-navy-900 py-3.5">
        <div className="animate-marquee flex w-max items-center gap-8 whitespace-nowrap text-xs font-medium text-gold-300/90">
          {[...LANGUAGES, ...LANGUAGES, ...LANGUAGES].map((lang, idx) => (
            <span key={`${lang}-${idx}`} className="inline-flex items-center gap-8">
              <span>{lang}</span>
              <span aria-hidden="true" className="text-gold-500/50">
                ✦
              </span>
            </span>
          ))}
        </div>
      </div>

      {/* Scripted Story Demo (Illustration) */}
      <section
        id="story-demo"
        onMouseEnter={() => setStoryPaused(true)}
        onMouseLeave={() => setStoryPaused(false)}
        className="border-b border-gold-500/20 bg-navy-950 py-16"
      >
        <div className="mx-auto max-w-6xl px-6">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="flex items-center gap-2">
                <span className="rounded-full border border-gold-500/40 bg-navy-900 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.18em] text-gold-300">
                  Illustration
                </span>
                <span className="text-xs text-slate-400">
                  {storyPaused ? "Paused on hover" : "Auto-playing story"}
                </span>
              </div>
              <h2 className="mt-2 font-display text-3xl font-semibold text-ivory sm:text-4xl">
                Watch one request run end-to-end
              </h2>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {STORY_STEPS.map((s, idx) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => setStoryStep(idx)}
                  className={`rounded-lg px-2.5 py-1.5 text-[11px] font-medium transition ${storyStep === idx
                    ? "bg-gold-500 text-navy-950"
                    : "border border-gold-500/20 bg-navy-900 text-slate-300 hover:text-ivory"
                    }`}
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-6 rounded-2xl border border-gold-500/30 bg-navy-900/80 p-6 shadow-royal-lg">
            <p className="text-xs font-medium text-gold-300">
              {STORY_STEPS[storyStep].caption}
            </p>

            <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
              {/* Guest Arabic Message */}
              <div
                className={`rounded-xl border p-4 transition duration-200 ${storyStep === 0
                  ? "border-gold-500 bg-navy-800/80"
                  : "border-gold-500/20 bg-navy-950/60"
                  }`}
              >
                <div className="text-[11px] font-semibold uppercase tracking-wider text-gold-300">
                  Guest · Arabic
                </div>
                <p
                  lang="ar"
                  dir="rtl"
                  className="mt-2 font-arabic text-sm leading-relaxed text-ivory"
                >
                  التكييف ضعيف في الغرفة ٤١٢، نحتاج مناشف إضافية وطاولة لأربعة أشخاص الساعة ٨ مساءً.
                </p>
              </div>

              {/* Tasks + Hindi Staff View + Recovery */}
              <div
                className={`rounded-xl border p-4 transition duration-200 ${storyStep >= 1 && storyStep <= 4
                  ? "border-gold-500 bg-navy-800/80"
                  : "border-gold-500/20 bg-navy-950/60"
                  }`}
              >
                <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-gold-300">
                  <span>Operations Queue</span>
                  {storyStep === 3 && (
                    <span className="inline-flex items-center gap-1 text-amber-300">
                      <BellRing className="h-3 w-3" /> Reminder #1
                    </span>
                  )}
                  {storyStep === 4 && (
                    <span className="inline-flex items-center gap-1 text-gold-300">
                      <RefreshCw className="h-3 w-3" /> Reassigned
                    </span>
                  )}
                </div>

                {storyStep === 0 ? (
                  <p className="mt-3 text-xs text-slate-400">
                    Waiting for Tamam triage...
                  </p>
                ) : (
                  <div className="mt-2.5 space-y-2 text-xs">
                    <div className="rounded-lg border border-gold-500/25 bg-navy-950/70 px-3 py-2">
                      <div className="font-medium text-ivory">
                        {storyStep >= 2 ? (
                          <span lang="hi" className="font-devanagari">
                            कमरा 412 में एसी की जांच करें (Engineering)
                          </span>
                        ) : (
                          "Engineering · Inspect AC in Room 412"
                        )}
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-400">
                        {storyStep === 4
                          ? "Reassigned to Tariq N. · On shift"
                          : "Assigned to Ravi K. · Hindi"}
                      </div>
                    </div>
                    <div className="flex items-center justify-between rounded-lg border border-gold-500/15 bg-navy-950/50 px-3 py-1.5 text-[11px] text-slate-300">
                      <span>Housekeeping · Extra towels</span>
                      <span className="text-emerald-300">Done</span>
                    </div>
                    <div className="flex items-center justify-between rounded-lg border border-gold-500/15 bg-navy-950/50 px-3 py-1.5 text-[11px] text-slate-300">
                      <span>F&amp;B · Al Majlis table for 4 (20:00)</span>
                      <span className="text-emerald-300">Done</span>
                    </div>
                  </div>
                )}
              </div>

              {/* Guest Verification */}
              <div
                className={`flex flex-col justify-between rounded-xl border p-4 transition duration-200 ${storyStep === 5
                  ? "border-emerald-500/60 bg-emerald-950/30"
                  : "border-gold-500/20 bg-navy-950/60"
                  }`}
              >
                <div className="text-[11px] font-semibold uppercase tracking-wider text-gold-300">
                  Guest Confirmation
                </div>
                {storyStep === 5 ? (
                  <div className="animate-gold-check mt-3 flex items-center gap-2.5">
                    <div className="flex h-9 w-9 items-center justify-center rounded-full bg-emerald-500/20 text-emerald-300">
                      <CheckCircle2 className="h-5 w-5" />
                    </div>
                    <div>
                      <div className="text-sm font-semibold text-ivory">Verified</div>
                      <div className="text-xs text-slate-300">
                        Guest confirmed Room 412 is cool and settled.
                      </div>
                    </div>
                  </div>
                ) : (
                  <p className="mt-3 text-xs text-slate-400">
                    Tamam confirms completion with the guest before closing.
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>
      </section>

      <Suspense
        fallback={
          <div className="bg-ivory py-20 text-center text-xs text-muted">Loading details...</div>
        }
      >
        <LandingSections onOpenDemo={() => navigate(loginPath)} />
      </Suspense>
    </div>
  );
}

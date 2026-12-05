import {
  ArrowRight,
  BellRing,
  CheckCircle2,
  Clock,
  MessageSquare,
  RefreshCw,
  Shield,
  Sparkles,
  User,
  UtensilsCrossed,
  Wrench,
} from "lucide-react";
import { Suspense, lazy, useEffect, useState, type MouseEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button, Modal } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError } from "../lib/api";
import { getHomePathForRole, type Role } from "../types/auth";

const LandingSections = lazy(() => import("../components/landing/LandingSections"));

function IslamicGeometricBackdrop() {
  return (
    <div
      aria-hidden="true"
      className="animate-slow-drift pointer-events-none absolute -inset-12 opacity-[0.07]"
    >
      <svg className="h-full w-full" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <pattern id="tamam-star" width="96" height="96" patternUnits="userSpaceOnUse">
            <path
              d="M48 4 L60 36 L92 48 L60 60 L48 92 L36 60 L4 48 L36 36 Z"
              fill="none"
              stroke="#C9A24B"
              strokeWidth="1"
            />
            <rect
              x="20"
              y="20"
              width="56"
              height="56"
              fill="none"
              stroke="#C9A24B"
              strokeWidth="0.75"
              transform="rotate(45 48 48)"
            />
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#tamam-star)" />
      </svg>
    </div>
  );
}

function HairlineSkyline() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 1440 110"
      preserveAspectRatio="none"
      className="pointer-events-none absolute inset-x-0 bottom-0 h-20 w-full opacity-35"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      <path
        d="M0 108 H120 V74 H168 V108 H210 V58 H250 V42 H265 V58 H298 V108 H360 V64 H415 V108 H470 V80 H520 V46 H548 V22 L556 6 L564 22 V46 H592 V108 H660 V70 H710 V108 H770 V52 H825 V108 H885 V68 H940 V38 H978 V68 H1015 V108 H1090 V60 H1145 V108 H1210 V48 H1258 V108 H1320 V76 H1380 V108 H1440"
        stroke="#C9A24B"
        strokeWidth="1"
      />
    </svg>
  );
}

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

/**
 * Public landing page for Tamam with royal Gulf hero, glassmorphism mock,
 * scripted story illustration, language marquee, and demo role picker.
 */
export function LandingPage() {
  const { user, demoLogin } = useAuth();
  const navigate = useNavigate();

  const [demoOpen, setDemoOpen] = useState(false);
  const [demoLoadingRole, setDemoLoadingRole] = useState<Role | null>(null);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [scrolled, setScrolled] = useState(false);
  const [spotlight, setSpotlight] = useState({ x: 50, y: 35 });
  const [storyStep, setStoryStep] = useState(0);
  const [storyPaused, setStoryPaused] = useState(false);

  useEffect(() => {
    function onScroll() {
      setScrolled(window.scrollY > 12);
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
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

  function handleHeroMouseMove(e: MouseEvent<HTMLDivElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / rect.width) * 100);
    const y = Math.round(((e.clientY - rect.top) / rect.height) * 100);
    setSpotlight({ x, y });
  }

  async function handleDemoRole(role: Role) {
    setDemoLoadingRole(role);
    setDemoError(null);
    try {
      const loggedIn = await demoLogin(role);
      setDemoOpen(false);
      navigate(getHomePathForRole(loggedIn.role));
    } catch (err) {
      setDemoError(
        err instanceof ApiError
          ? err.message
          : "Demo login is unavailable. Please sign in manually.",
      );
    } finally {
      setDemoLoadingRole(null);
    }
  }

  return (
    <div className="min-h-screen bg-navy-950 text-ivory">
      {/* Sticky Nav with Blur on Scroll */}
      <header
        className={`sticky top-0 z-40 border-b transition-all duration-200 ${
          scrolled
            ? "border-gold-500/30 bg-navy-950/85 backdrop-blur-md shadow-royal"
            : "border-gold-500/15 bg-navy-950/95"
        }`}
      >
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <Link to="/" className="flex items-baseline gap-2.5">
            <span className="font-display text-2xl font-semibold tracking-tight text-ivory">
              Tamam
            </span>
            <span lang="ar" dir="rtl" className="font-arabic text-base text-gold-300">
              تمام
            </span>
          </Link>

          <nav className="hidden items-center gap-6 text-xs font-medium text-slate-300 sm:flex">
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

          <div className="flex items-center gap-2.5">
            {user ? (
              <Link to={getHomePathForRole(user.role)}>
                <Button size="sm">Open app</Button>
              </Link>
            ) : (
              <>
                <Link to="/login">
                  <Button variant="ghost" size="sm" className="text-slate-200">
                    Sign in
                  </Button>
                </Link>
                <Button size="sm" onClick={() => setDemoOpen(true)}>
                  Enter live demo
                </Button>
              </>
            )}
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <div
        onMouseMove={handleHeroMouseMove}
        className="relative overflow-hidden border-b border-gold-500/20 bg-navy-950"
      >
        <IslamicGeometricBackdrop />

        {/* Cursor-following soft gold spotlight */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 transition-opacity duration-300"
          style={{
            background: `radial-gradient(520px circle at ${spotlight.x}% ${spotlight.y}%, rgba(201, 162, 75, 0.14), transparent 65%)`,
          }}
        />

        {/* Fine film-grain overlay */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 opacity-[0.035]"
          style={{
            backgroundImage:
              "url(\"data:image/svg+xml,%3Csvg viewBox='0 0 120 120' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.8' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E\")",
          }}
        />

        {/* Large faint تمام watermark */}
        <div
          aria-hidden="true"
          lang="ar"
          dir="rtl"
          style={{ color: "#E4CB8A", opacity: 0.045 }}
          className="pointer-events-none absolute inset-x-0 top-6 z-0 flex select-none justify-center font-arabic text-[13rem] leading-none sm:text-[19rem]"
        >
          تمام
        </div>

        <section className="relative z-10 mx-auto grid max-w-6xl grid-cols-1 items-center gap-12 px-6 pb-24 pt-16 lg:grid-cols-12 lg:pb-28 lg:pt-20">
          <div className="lg:col-span-6">
            <p className="text-xs font-semibold uppercase tracking-[0.22em] text-gold-300">
              Al Noor Grand Dubai · Operations Agent
            </p>
            <h1 className="mt-4 font-display text-5xl font-semibold leading-[1.02] tracking-tight text-ivory sm:text-6xl lg:text-7xl">
              Every request,{" "}
              <span
                style={{
                  backgroundImage: "linear-gradient(90deg, #E4CB8A 0%, #C9A24B 50%, #E4CB8A 100%)",
                  WebkitBackgroundClip: "text",
                  color: "transparent",
                }}
                className="bg-gradient-to-r from-gold-300 via-gold-500 to-gold-300 bg-clip-text text-transparent"
              >
                tamam.
              </span>
            </h1>
            <p className="mt-5 max-w-[60ch] text-base leading-relaxed text-slate-300">
              The AI operations agent for hotels. It doesn&apos;t just take a request. It follows
              it across departments and languages until it&apos;s done.
            </p>

            {/* Staggered floating capability chips */}
            <div className="mt-6 flex flex-wrap gap-2">
              {[
                { label: "7 languages", delay: "0ms" },
                { label: "Live SLA recovery", delay: "90ms" },
                { label: "Zero unsafe actions", delay: "180ms" },
              ].map((chip) => (
                <span
                  key={chip.label}
                  style={{ animationDelay: chip.delay }}
                  className="animate-slide-in rounded-full border border-gold-500/30 bg-navy-900/70 px-3 py-1 text-xs font-medium text-gold-300 backdrop-blur"
                >
                  {chip.label}
                </span>
              ))}
            </div>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              {user ? (
                <Link to={getHomePathForRole(user.role)}>
                  <Button size="lg">
                    <span>Open app</span>
                    <ArrowRight className="h-4 w-4" />
                  </Button>
                </Link>
              ) : (
                <Button size="lg" onClick={() => setDemoOpen(true)}>
                  <span>Enter live demo</span>
                  <ArrowRight className="h-4 w-4" />
                </Button>
              )}
              <a href="#how-it-works">
                <Button variant="secondary" size="lg" className="text-gold-300">
                  See how it works
                </Button>
              </a>
            </div>
          </div>

          {/* Glassmorphism Product Mock */}
          <div className="lg:col-span-6">
            <div className="animate-gentle-float rounded-2xl border border-gold-500/35 bg-navy-900/65 p-5 shadow-royal-lg backdrop-blur-md">
              <div className="flex items-center justify-between border-b border-gold-500/20 pb-3 text-xs text-slate-300">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-7 w-7 items-center justify-center rounded-full border border-gold-500/40 bg-navy-800 text-[11px] font-semibold text-gold-300">
                    LN
                  </span>
                  <div>
                    <span className="font-semibold text-ivory">Room 412</span>
                    <span className="mx-1.5 text-slate-500">·</span>
                    <span className="text-slate-300">Layla N.</span>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1 rounded-full border border-gold-500/30 bg-navy-950/70 px-2.5 py-0.5 font-mono text-[11px] tabular-nums text-gold-300">
                    <Clock className="h-3 w-3" />
                    SLA 03:42
                  </span>
                  <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                    Verified
                  </span>
                </div>
              </div>

              <div className="mt-4 flex justify-end">
                <div className="max-w-[85%] rounded-2xl border border-gold-500/35 bg-navy-800/90 px-4 py-2.5 text-xs leading-relaxed text-ivory">
                  &ldquo;AC is weak, need extra towels, and a table for four at 8pm.&rdquo;
                </div>
              </div>

              <div className="mt-4 space-y-2.5">
                {[
                  {
                    dept: "Engineering",
                    icon: Wrench,
                    initials: "AK",
                    title: "Inspect AC cooling in Room 412",
                    lang: "Urdu · High",
                    status: "Completed",
                    delay: "60ms",
                  },
                  {
                    dept: "Housekeeping",
                    icon: Sparkles,
                    initials: "MS",
                    title: "Deliver 2 extra bath towels",
                    lang: "Tagalog · Normal",
                    status: "Completed",
                    delay: "140ms",
                  },
                  {
                    dept: "F&B",
                    icon: UtensilsCrossed,
                    initials: "FA",
                    title: "Al Majlis table for 4 at 20:00",
                    lang: "Arabic · Normal",
                    status: "Acknowledged",
                    delay: "220ms",
                  },
                ].map((item) => {
                  const Icon = item.icon;
                  return (
                    <div
                      key={item.dept}
                      style={{ animationDelay: item.delay }}
                      className="animate-slide-in flex items-center justify-between gap-3 rounded-xl border border-gold-500/20 bg-navy-950/70 px-3.5 py-2.5 text-xs backdrop-blur-sm"
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-gold-500/25 bg-navy-900 text-gold-300">
                          <Icon className="h-4 w-4" />
                        </div>
                        <div className="min-w-0">
                          <div className="truncate font-medium text-ivory">{item.title}</div>
                          <div className="mt-0.5 text-[11px] text-slate-400">
                            {item.dept} · {item.lang}
                          </div>
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="hidden h-6 w-6 items-center justify-center rounded-full bg-navy-800 text-[10px] font-semibold text-gold-300 sm:inline-flex">
                          {item.initials}
                        </span>
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-gold-300">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                          {item.status}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </section>

        <HairlineSkyline />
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
                  className={`rounded-lg px-2.5 py-1.5 text-[11px] font-medium transition ${
                    storyStep === idx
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
                className={`rounded-xl border p-4 transition duration-200 ${
                  storyStep === 0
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
                className={`rounded-xl border p-4 transition duration-200 ${
                  storyStep >= 1 && storyStep <= 4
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
                className={`flex flex-col justify-between rounded-xl border p-4 transition duration-200 ${
                  storyStep === 5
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
        <LandingSections onOpenDemo={() => setDemoOpen(true)} />
      </Suspense>

      <Modal
        open={demoOpen}
        onClose={() => setDemoOpen(false)}
        title="Enter live demo"
        subtitle="Choose a role at Al Noor Grand Dubai (synthetic sandbox data)."
      >
        <div className="space-y-3">
          {(
            [
              {
                role: "guest" as Role,
                title: "Guest",
                desc: "Chat in any language, check dining/stock, confirm resolution.",
                icon: MessageSquare,
              },
              {
                role: "staff" as Role,
                title: "Staff",
                desc: "Receive auto-translated tasks and update progress.",
                icon: Wrench,
              },
              {
                role: "manager" as Role,
                title: "Manager",
                desc: "Live overview, approvals, recovery, audit trail, ROI, scorecard.",
                icon: Shield,
              },
            ] as const
          ).map((opt) => {
            const Icon = opt.icon;
            return (
              <button
                key={opt.role}
                type="button"
                disabled={demoLoadingRole !== null}
                onClick={() => void handleDemoRole(opt.role)}
                className="flex min-h-[44px] w-full items-center gap-3.5 rounded-xl border border-gold-500/25 bg-navy-950/70 p-3.5 text-left transition hover:border-gold-500 hover:bg-navy-800 disabled:opacity-50"
              >
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-gold-500/30 bg-navy-900 text-gold-300">
                  <Icon className="h-5 w-5" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-ivory">
                    {demoLoadingRole === opt.role ? `Signing in as ${opt.title}...` : opt.title}
                  </div>
                  <div className="text-xs text-slate-400">{opt.desc}</div>
                </div>
                <ArrowRight className="h-4 w-4 text-gold-300" />
              </button>
            );
          })}

          {demoError && (
            <p className="rounded-xl border border-danger/40 bg-danger/15 px-3 py-2 text-xs text-rose-200">
              {demoError}
            </p>
          )}

          <div className="pt-2 text-center">
            <Link
              to="/login"
              onClick={() => setDemoOpen(false)}
              className="inline-flex items-center gap-1.5 text-xs text-gold-300 hover:underline"
            >
              <User className="h-3.5 w-3.5" />
              <span>Or sign in with email &amp; password</span>
            </Link>
          </div>
        </div>
      </Modal>
    </div>
  );
}

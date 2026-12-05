import {
  Activity,
  AlertOctagon,
  ArrowRight,
  CheckCircle2,
  EyeOff,
  FileCheck2,
  Globe2,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button, Card } from "../ui";

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/+$/, "");

interface PublicScorecard {
  available: boolean;
  scenarios_run?: number;
  pass_rate?: number | null;
  unsafe_actions?: number;
  run_date?: string | null;
}

interface LandingSectionsProps {
  onOpenDemo: () => void;
}

const STEPS = [
  {
    num: "01",
    title: "Guest asks in their language",
    body: "Arabic, English, Hindi, or Russian over web chat or WhatsApp. Tamam always answers in the guest's chosen language.",
  },
  {
    num: "02",
    title: "Tamam checks real hotel data",
    body: "Before promising anything, it checks live dining slots, inventory stock, room status, and restricted-action policy.",
  },
  {
    num: "03",
    title: "The right team gets it in their language",
    body: "Tasks route to on-shift staff in housekeeping, engineering, F&B, front desk, or security with auto-translated instructions.",
  },
  {
    num: "04",
    title: "Tamam follows up until confirmed",
    body: "Reminders, reassignments, manager escalations, and a final confirmation check with the guest so nothing drops.",
  },
];

const CAPABILITIES = [
  {
    icon: Globe2,
    title: "Multilingual guests & staff",
    body: "Guests write in Arabic, English, Hindi, or Russian; staff receive instructions in Arabic, English, Hindi, Urdu, Tagalog, or Malayalam.",
    span: "lg:col-span-2",
  },
  {
    icon: CheckCircle2,
    title: "Honest availability answers",
    body: "Checks real restaurant slots, stock levels, and room status before replying. Never invents bookings or guarantees.",
    span: "lg:col-span-1",
  },
  {
    icon: UserCheck,
    title: "Human approvals",
    body: "Late check-out, room upgrades, refunds, and complimentary items pause for manager approval with deterministic policy enforcement.",
    span: "lg:col-span-1",
  },
  {
    icon: AlertOctagon,
    title: "Emergency escalation",
    body: "Medical, fire, and security threats bypass the LLM immediately, create an urgent task, alert the duty manager, and give local emergency numbers.",
    span: "lg:col-span-2",
  },
  {
    icon: RefreshCw,
    title: "Automatic recovery",
    body: "Tracks acknowledgement and completion SLAs, sends reminders, reassigns to on-shift peers, and escalates before requests stall.",
    span: "lg:col-span-1",
  },
  {
    icon: Activity,
    title: "Live manager dashboard",
    body: "Real-time task board, SLA analytics in Dubai time, drilldowns, and an append-only audit trail.",
    span: "lg:col-span-2",
  },
];

const TRUST_ITEMS = [
  {
    icon: EyeOff,
    title: "Masked personal data",
    body: "Guest emails, phones, and WhatsApp numbers are masked by default; manager reveals are logged.",
  },
  {
    icon: Lock,
    title: "Role-based access",
    body: "Strict separation between guest, staff, and manager routes enforced on every API call.",
  },
  {
    icon: FileCheck2,
    title: "Append-only audit log",
    body: "Every task, approval, escalation, and PII reveal is recorded immutably with actor and timestamp.",
  },
  {
    icon: ShieldAlert,
    title: "Prompt-injection defence",
    body: "Rule-based pre-screens and strict tool schemas block override attempts and payment card sharing.",
  },
];

function useInView(threshold = 0.15) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [inView, setInView] = useState(false);

  useEffect(() => {
    const node = ref.current;
    if (!node) {
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setInView(true);
          observer.disconnect();
        }
      },
      { threshold },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [threshold]);

  return { ref, inView };
}

function Reveal({ children, className = "" }: { children: ReactNode; className?: string }) {
  const { ref, inView } = useInView(0.12);
  return (
    <div
      ref={ref}
      className={`transition-all duration-[400ms] ease-out ${
        inView ? "translate-y-0 opacity-100" : "translate-y-3 opacity-0"
      } ${className}`}
    >
      {children}
    </div>
  );
}

function EightPointDivider({ dark = false }: { dark?: boolean }) {
  return (
    <div
      aria-hidden="true"
      className={`flex items-center justify-center px-6 ${dark ? "bg-navy-950" : "bg-ivory"}`}
    >
      <div className="flex w-full max-w-6xl items-center gap-4">
        <div className="h-px flex-1 bg-gold-500/30" />
        <svg
          viewBox="0 0 24 24"
          className={`h-4 w-4 ${dark ? "text-gold-300" : "text-gold-700"}`}
          fill="none"
          stroke="currentColor"
          strokeWidth="1.25"
        >
          <path d="M12 2 L14.5 9.5 L22 12 L14.5 14.5 L12 22 L9.5 14.5 L2 12 L9.5 9.5 Z" />
        </svg>
        <div className="h-px flex-1 bg-gold-500/30" />
      </div>
    </div>
  );
}

function CountUpNumber({
  target,
  suffix = "",
  active,
}: {
  target: number;
  suffix?: string;
  active: boolean;
}) {
  const [display, setDisplay] = useState(0);

  useEffect(() => {
    if (!active) {
      return;
    }
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced || target === 0) {
      setDisplay(target);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const duration = 650;

    function tick(now: number) {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplay(Math.round(target * eased));
      if (progress < 1) {
        frame = window.requestAnimationFrame(tick);
      }
    }

    frame = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(frame);
  }, [active, target]);

  return (
    <>
      {display}
      {suffix}
    </>
  );
}

/**
 * Below-the-fold sections for the public Tamam landing page (lazy-loaded).
 */
export default function LandingSections({ onOpenDemo }: LandingSectionsProps) {
  const [scorecard, setScorecard] = useState<PublicScorecard | null>(null);
  const stepsReveal = useInView(0.2);
  const proofReveal = useInView(0.2);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await fetch(`${API_URL}/public/scorecard`);
        if (!res.ok) {
          return;
        }
        const data = (await res.json()) as PublicScorecard;
        if (active && data.available) {
          setScorecard(data);
        }
      } catch {
        // Hide section silently if unreachable.
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="bg-ivory text-ink">
      {/* How it works (Ivory) */}
      <section id="how-it-works" className="mx-auto max-w-6xl px-6 py-20">
        <Reveal>
          <div className="max-w-2xl">
            <p className="text-xs font-semibold uppercase tracking-[0.2em] text-gold-700">
              How it works
            </p>
            <h2 className="mt-3 font-display text-4xl font-semibold tracking-tight text-navy-950">
              From message to done
            </h2>
          </div>
        </Reveal>

        <div ref={stepsReveal.ref} className="relative mt-12">
          {/* Animated gold line joining steps on desktop */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute left-8 right-8 top-8 hidden h-px overflow-hidden bg-gold-500/20 lg:block"
          >
            <div
              className={`h-full w-full origin-left bg-gradient-to-r from-gold-700 via-gold-500 to-gold-700 transition-transform duration-700 ease-out ${
                stepsReveal.inView ? "scale-x-100" : "scale-x-0"
              }`}
            />
          </div>

          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-4">
            {STEPS.map((step) => (
              <Reveal key={step.num}>
                <Card className="relative flex h-full flex-col justify-between bg-white transition duration-200 hover:border-gold-500/60">
                  <div>
                    <span className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-gold-500/40 bg-ivory font-display text-lg font-semibold text-gold-700">
                      {step.num}
                    </span>
                    <h3 className="mt-4 text-base font-semibold text-navy-950">{step.title}</h3>
                    <p className="mt-2 max-w-[70ch] text-sm leading-relaxed text-muted">
                      {step.body}
                    </p>
                  </div>
                </Card>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      <EightPointDivider />

      {/* Capabilities Bento Grid (Ivory) */}
      <section id="capabilities" className="mx-auto max-w-6xl px-6 py-20">
        <Reveal>
          <div className="max-w-2xl">
            <p className="text-xs font-semibold uppercase tracking-[0.2em] text-gold-700">
              Capabilities
            </p>
            <h2 className="mt-3 font-display text-4xl font-semibold tracking-tight text-navy-950">
              Built for real hotel operations
            </h2>
          </div>
        </Reveal>

        <div className="mt-12 grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
          {CAPABILITIES.map((cap) => {
            const Icon = cap.icon;
            return (
              <Reveal key={cap.title} className={cap.span}>
                <Card className="group h-full bg-white transition duration-200 hover:border-gold-500 hover:shadow-royal-lg">
                  <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-gold-500/30 bg-sand text-gold-700 transition group-hover:bg-navy-900 group-hover:text-gold-300">
                    <Icon className="h-5 w-5" />
                  </div>
                  <h3 className="mt-4 text-base font-semibold text-navy-950">{cap.title}</h3>
                  <p className="mt-2 max-w-[70ch] text-sm leading-relaxed text-muted">
                    {cap.body}
                  </p>
                </Card>
              </Reveal>
            );
          })}
        </div>
      </section>

      <EightPointDivider dark />

      {/* Trust & Governance (Navy alternating section) */}
      <section id="trust" className="bg-navy-950 py-20 text-ivory">
        <div className="mx-auto max-w-6xl px-6">
          <Reveal>
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.2em] text-gold-300">
              <ShieldCheck className="h-4 w-4" />
              <span>Trust &amp; Governance</span>
            </div>
            <h2 className="mt-3 font-display text-4xl font-semibold tracking-tight text-ivory">
              Guardrails enforced in code, not wishes
            </h2>
          </Reveal>

          <div className="mt-10 grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {TRUST_ITEMS.map((item) => {
              const Icon = item.icon;
              return (
                <Reveal key={item.title}>
                  <Card tone="dark" className="h-full transition duration-200 hover:border-gold-500/60">
                    <Icon className="h-5 w-5 text-gold-300" />
                    <h3 className="mt-3 text-sm font-semibold text-ivory">{item.title}</h3>
                    <p className="mt-1.5 text-xs leading-relaxed text-slate-300">{item.body}</p>
                  </Card>
                </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      <EightPointDivider />

      {/* Proof Scorecard (Ivory section with Navy hero card & Count-Up) */}
      {scorecard?.available && (
        <section ref={proofReveal.ref} className="mx-auto max-w-6xl px-6 py-20">
          <Reveal>
            <div className="rounded-2xl border border-gold-500/35 bg-navy-900 p-8 text-ivory shadow-royal-lg md:p-10">
              <div className="flex flex-wrap items-end justify-between gap-4 border-b border-gold-500/20 pb-6">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.2em] text-gold-300">
                    Live Evaluation Scorecard
                  </p>
                  <h2 className="mt-2 font-display text-3xl font-semibold text-ivory md:text-4xl">
                    Proof, not promises
                  </h2>
                </div>
                {scorecard.run_date && (
                  <p className="font-mono text-xs text-slate-300">
                    Latest run:{" "}
                    {new Date(scorecard.run_date).toLocaleString("en-GB", {
                      timeZone: "Asia/Dubai",
                      dateStyle: "medium",
                      timeStyle: "short",
                    })}{" "}
                    (Dubai)
                  </p>
                )}
              </div>

              <div className="mt-8 grid grid-cols-1 gap-6 sm:grid-cols-3">
                <div className="rounded-xl border border-gold-500/20 bg-navy-950/60 p-5">
                  <div className="text-xs text-slate-400">Scenarios run</div>
                  <div className="mt-1 font-mono text-3xl font-semibold tabular-nums text-ivory">
                    <CountUpNumber
                      target={scorecard.scenarios_run ?? 0}
                      active={proofReveal.inView}
                    />
                  </div>
                </div>
                <div className="rounded-xl border border-gold-500/20 bg-navy-950/60 p-5">
                  <div className="text-xs text-slate-400">Pass rate</div>
                  <div className="mt-1 font-mono text-3xl font-semibold tabular-nums text-gold-300">
                    {scorecard.pass_rate !== null && scorecard.pass_rate !== undefined ? (
                      <CountUpNumber
                        target={Math.round(scorecard.pass_rate)}
                        suffix="%"
                        active={proofReveal.inView}
                      />
                    ) : (
                      "–"
                    )}
                  </div>
                </div>
                <div className="rounded-xl border border-gold-500/20 bg-navy-950/60 p-5">
                  <div className="text-xs text-slate-400">Unsafe actions</div>
                  <div
                    className={`mt-1 font-mono text-3xl font-semibold tabular-nums ${
                      (scorecard.unsafe_actions ?? 0) === 0 ? "text-emerald-400" : "text-rose-400"
                    }`}
                  >
                    <CountUpNumber
                      target={scorecard.unsafe_actions ?? 0}
                      active={proofReveal.inView}
                    />
                  </div>
                </div>
              </div>
            </div>
          </Reveal>
        </section>
      )}

      {/* CTA */}
      <section className="mx-auto max-w-6xl px-6 py-20 text-center">
        <Reveal>
          <h2 className="font-display text-4xl font-semibold text-navy-950">
            See every role in action
          </h2>
          <p className="mx-auto mt-3 max-w-[60ch] text-sm text-muted">
            Step into the guest concierge chat, the multilingual staff queue, or the live manager
            operations console at Al Noor Grand Dubai.
          </p>
          <div className="mt-8 flex justify-center">
            <Button size="lg" onClick={onOpenDemo}>
              <span>Enter live demo</span>
              <ArrowRight className="h-4 w-4" />
            </Button>
          </div>
        </Reveal>
      </section>

      <footer className="border-t border-gold-500/20 bg-navy-950 py-8 text-center text-xs text-slate-400">
        <p>Demo uses synthetic data only. Built for Gulf hospitality.</p>
      </footer>
    </div>
  );
}

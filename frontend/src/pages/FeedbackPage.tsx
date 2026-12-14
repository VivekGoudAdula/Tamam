import { CheckCircle2, ExternalLink, Star, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Button, Card } from "../components/ui";
import { apiRequest } from "../lib/api";

type FbLang = "en" | "ar" | "hi" | "ru";

const COPY: Record<
  FbLang,
  {
    title: string;
    subtitle: string;
    overall: string;
    cleanliness: string;
    staff: string;
    dining: string;
    value: string;
    requests: string;
    commentLabel: string;
    commentPlaceholder: string;
    contactMe: string;
    submit: string;
    update: string;
    thankYouTitle: string;
    thankYouBody: string;
    shareReview: string;
    editBtn: string;
  }
> = {
  en: {
    title: "How was your stay?",
    subtitle: "Your feedback helps us make every stay memorable.",
    overall: "Overall rating *",
    cleanliness: "Room cleanliness",
    staff: "Staff service",
    dining: "Dining",
    value: "Value",
    requests: "How well were your requests handled?",
    commentLabel: "Comments (optional)",
    commentPlaceholder: "Share what went well or what we can improve...",
    contactMe: "Please have the manager contact me",
    submit: "Submit feedback",
    update: "Update feedback",
    thankYouTitle: "Thank you for your feedback",
    thankYouBody: "We truly appreciate you taking the time to share your experience.",
    shareReview: "Share your review",
    editBtn: "Edit feedback (available for 24h)",
  },
  ar: {
    title: "كيف كانت إقامتك؟",
    subtitle: "رأيك يساعدنا على تقديم تجربة أفضل دائماً.",
    overall: "التقييم العام *",
    cleanliness: "نظافة الغرفة",
    staff: "خدمة الموظفين",
    dining: "المطاعم",
    value: "القيمة مقابل السعر",
    requests: "كيف تم التعامل مع طلباتك؟",
    commentLabel: "ملاحظات إضافية (اختياري)",
    commentPlaceholder: "شاركنا ما أعجبك أو ما يمكننا تحسينه...",
    contactMe: "يرجى أن يتواصل معي المدير",
    submit: "إرسال التقييم",
    update: "تحديث التقييم",
    thankYouTitle: "شكراً لمشاركة رأيك",
    thankYouBody: "نقدّر وقتك وملاحظاتك القيمة.",
    shareReview: "شارك تقييمك",
    editBtn: "تعديل التقييم (متاح خلال 24 ساعة)",
  },
  hi: {
    title: "आपका प्रवास कैसा रहा?",
    subtitle: "आपकी प्रतिक्रिया हमें सेवा बेहतर बनाने में मदद करती है।",
    overall: "कुल रेटिंग *",
    cleanliness: "कमरे की सफाई",
    staff: "स्टाफ सेवा",
    dining: "डाइनिंग",
    value: "मूल्य",
    requests: "आपके अनुरोध कितनी अच्छी तरह संभाले गए?",
    commentLabel: "टिप्पणी (वैकल्पिक)",
    commentPlaceholder: "बताएं क्या अच्छा रहा या हम क्या सुधार सकते हैं...",
    contactMe: "कृपया मैनेजर से संपर्क करवाएं",
    submit: "फीडबैक भेजें",
    update: "फीडबैक अपडेट करें",
    thankYouTitle: "आपके फीडबैक के लिए धन्यवाद",
    thankYouBody: "अपना अनुभव साझा करने के लिए आपका बहुत धन्यवाद।",
    shareReview: "अपना रिव्यू साझा करें",
    editBtn: "फीडबैक संपादित करें (24 घंटे तक उपलब्ध)",
  },
  ru: {
    title: "Как прошло ваше пребывание?",
    subtitle: "Ваш отзыв помогает нам становиться лучше.",
    overall: "Общая оценка *",
    cleanliness: "Чистота номера",
    staff: "Сервис персонала",
    dining: "Рестораны",
    value: "Соотношение цены и качества",
    requests: "Насколько хорошо выполнялись ваши запросы?",
    commentLabel: "Комментарий (необязательно)",
    commentPlaceholder: "Расскажите, что вам понравилось или что можно улучшить...",
    contactMe: "Пожалуйста, свяжитесь со мной (менеджер)",
    submit: "Отправить отзыв",
    update: "Обновить отзыв",
    thankYouTitle: "Спасибо за ваш отзыв",
    thankYouBody: "Мы искренне благодарим вас за уделённое время.",
    shareReview: "Поделиться отзывом",
    editBtn: "Редактировать отзыв (доступно 24 часа)",
  },
};

interface FeedbackFormState {
  status: string;
  editable: boolean;
  hotel: { name: string; slug: string; city: string };
  guest_name: string;
  room_number: string;
  language: FbLang;
  review_url: string;
  submission: {
    overall_rating: number;
    room_cleanliness?: number | null;
    staff_service?: number | null;
    dining?: number | null;
    value?: number | null;
    requests_handled?: number | null;
    comment: string;
    contact_requested: boolean;
  } | null;
}

function StarRow({
  label,
  value,
  onChange,
}: {
  label: string;
  value: number | null;
  onChange: (n: number) => void;
}) {
  return (
    <div className="space-y-1">
      <div className="text-xs font-medium text-slate-200">{label}</div>
      <div className="flex gap-1.5">
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            type="button"
            onClick={() => onChange(n)}
            aria-label={`${label}: ${n}`}
            className="rounded-lg p-1 transition hover:bg-white/5"
          >
            <Star
              className={`h-6 w-6 ${
                value !== null && n <= value ? "fill-gold-400 text-gold-400" : "text-slate-500"
              }`}
            />
          </button>
        ))}
      </div>
    </div>
  );
}

/**
 * Public mobile-first post-checkout guest feedback page at /f/:token.
 */
export function FeedbackPage() {
  const { token } = useParams<{ token: string }>();
  const [data, setData] = useState<FeedbackFormState | null>(null);
  const [lang, setLang] = useState<FbLang>("en");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);

  const [overall, setOverall] = useState<number>(5);
  const [cleanliness, setCleanliness] = useState<number | null>(null);
  const [staff, setStaff] = useState<number | null>(null);
  const [dining, setDining] = useState<number | null>(null);
  const [valueScore, setValueScore] = useState<number | null>(null);
  const [requestsHandled, setRequestsHandled] = useState<number | null>(null);
  const [comment, setComment] = useState("");
  const [contactRequested, setContactRequested] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitErr, setSubmitErr] = useState("");
  const [submittedRes, setSubmittedRes] = useState<{ review_url: string } | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError("");
    try {
      const res = await apiRequest<FeedbackFormState>(`/public/feedback/${token}`);
      setData(res);
      if (res.language && res.language in COPY) setLang(res.language);
      if (res.submission) {
        setOverall(res.submission.overall_rating || 5);
        setCleanliness(res.submission.room_cleanliness ?? null);
        setStaff(res.submission.staff_service ?? null);
        setDining(res.submission.dining ?? null);
        setValueScore(res.submission.value ?? null);
        setRequestsHandled(res.submission.requests_handled ?? null);
        setComment(res.submission.comment || "");
        setContactRequested(Boolean(res.submission.contact_requested));
        setSubmittedRes({ review_url: res.review_url || "" });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Feedback link not found or expired.");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!token || submitting) return;
    setSubmitting(true);
    setSubmitErr("");
    try {
      const res = await apiRequest<{ submitted: boolean; review_url: string }>(
        `/public/feedback/${token}`,
        {
          method: "POST",
          body: JSON.stringify({
            overall_rating: overall,
            room_cleanliness: cleanliness,
            staff_service: staff,
            dining,
            value: valueScore,
            requests_handled: requestsHandled,
            comment,
            contact_requested: overall <= 3 ? contactRequested : false,
          }),
        },
      );
      setSubmittedRes({ review_url: res.review_url || "" });
      setEditing(false);
      await load();
    } catch (err) {
      setSubmitErr(err instanceof Error ? err.message : "Could not submit feedback.");
    } finally {
      setSubmitting(false);
    }
  }

  const t = COPY[lang];
  const isDone = data?.status === "submitted" && !editing && submittedRes !== null;

  return (
    <div dir={lang === "ar" ? "rtl" : "ltr"} className="min-h-screen bg-[#070E1A] px-4 py-8 text-ivory">
      <div className="mx-auto max-w-lg space-y-5">
        <div className="flex items-center justify-between">
          <Link to="/" className="font-display text-xl font-bold text-ivory">
            Tamam <span className="text-gold-400">تمام</span>
          </Link>
          <select
            aria-label="Language"
            value={lang}
            onChange={(e) => setLang(e.target.value as FbLang)}
            className="rounded-full border border-gold-500/30 bg-navy-900 px-3 py-1 text-xs text-ivory"
          >
            <option value="en">English</option>
            <option value="ar">العربية</option>
            <option value="hi">हिन्दी</option>
            <option value="ru">Русский</option>
          </select>
        </div>

        {loading && (
          <Card tone="dark" className="p-6">
            <div className="h-6 w-48 animate-pulse rounded bg-white/10" />
            <div className="mt-4 h-32 animate-pulse rounded bg-white/5" />
          </Card>
        )}

        {!loading && error && (
          <Card tone="dark" className="p-6 text-center">
            <XCircle className="mx-auto h-10 w-10 text-danger" />
            <h1 className="mt-3 font-display text-2xl text-ivory">Link unavailable</h1>
            <p className="mt-1 text-sm text-slate-300">{error}</p>
          </Card>
        )}

        {!loading && data && isDone && (
          <Card tone="dark" className="space-y-4 border border-gold-500/40 p-6 text-center">
            <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-400" />
            <p className="text-xs uppercase tracking-[0.2em] text-gold-300">{data.hotel.name}</p>
            <h1 className="font-display text-3xl text-ivory">{t.thankYouTitle}</h1>
            <p className="text-sm text-slate-300">{t.thankYouBody}</p>
            {submittedRes?.review_url && (
              <a
                href={submittedRes.review_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-2 rounded-full bg-gold-500 px-5 py-2.5 text-sm font-semibold text-navy-950"
              >
                <span>{t.shareReview}</span>
                <ExternalLink className="h-4 w-4" />
              </a>
            )}
            {data.editable && (
              <div>
                <button
                  type="button"
                  onClick={() => setEditing(true)}
                  className="text-xs text-gold-300 underline"
                >
                  {t.editBtn}
                </button>
              </div>
            )}
          </Card>
        )}

        {!loading && data && !isDone && (
          <Card tone="dark" className="space-y-5 border border-gold-500/35 p-6">
            <div>
              <p className="text-xs uppercase tracking-[0.2em] text-gold-300">
                {data.hotel.name} · Room {data.room_number}
              </p>
              <h1 className="mt-1 font-display text-3xl text-ivory">{t.title}</h1>
              <p className="mt-1 text-xs text-slate-300">{t.subtitle}</p>
            </div>

            <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
              <StarRow label={t.overall} value={overall} onChange={setOverall} />

              <div className="grid gap-4 border-t border-gold-500/15 pt-4 sm:grid-cols-2">
                <StarRow label={t.cleanliness} value={cleanliness} onChange={setCleanliness} />
                <StarRow label={t.staff} value={staff} onChange={setStaff} />
                <StarRow label={t.dining} value={dining} onChange={setDining} />
                <StarRow label={t.value} value={valueScore} onChange={setValueScore} />
              </div>

              <StarRow label={t.requests} value={requestsHandled} onChange={setRequestsHandled} />

              <label className="block space-y-1">
                <span className="text-xs font-medium text-slate-200">{t.commentLabel}</span>
                <textarea
                  rows={4}
                  maxLength={2000}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder={t.commentPlaceholder}
                  className="w-full rounded-xl border border-gold-500/30 bg-navy-950 px-3 py-2 text-sm text-ivory"
                />
              </label>

              {overall <= 3 && (
                <label className="flex items-center gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2.5 text-xs text-amber-200">
                  <input
                    type="checkbox"
                    checked={contactRequested}
                    onChange={(e) => setContactRequested(e.target.checked)}
                  />
                  <span>{t.contactMe}</span>
                </label>
              )}

              {submitErr && (
                <p className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-red-200">
                  {submitErr}
                </p>
              )}

              <Button type="submit" disabled={submitting} className="w-full">
                {submitting ? "..." : data.status === "submitted" ? t.update : t.submit}
              </Button>
            </form>
          </Card>
        )}
      </div>
    </div>
  );
}

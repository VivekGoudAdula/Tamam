import { Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button, Card, Input, Toast } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";

interface TaxLine {
  name: string;
  percent: number;
}

interface BookingSettings {
  hold_minutes: number;
  free_cancellation_hours: number;
  tax_lines: TaxLine[];
  per_night_fee_name: string;
  per_night_fee_amount: number;
  min_nights: number;
  max_nights: number;
  max_days_ahead: number;
  max_adults: number;
  max_children: number;
  late_cancellation_rule: "no_refund" | "first_night_retained" | "percentage_retained";
  late_cancellation_percent: number;
  auto_approve_extensions?: boolean;
  extension_payment_expiry_minutes?: number;
  early_departure_refund_policy?: "non_refundable" | "refund_on_request";
  early_departure_auto_refund?: boolean;
}

/**
 * Manager Booking Settings tab: hold duration, cancellation window, taxes/fees, and stay limits.
 */
export function BookingSettingsTab() {
  const [form, setForm] = useState<BookingSettings>({
    hold_minutes: 15,
    free_cancellation_hours: 48,
    tax_lines: [],
    per_night_fee_name: "",
    per_night_fee_amount: 0,
    min_nights: 1,
    max_nights: 30,
    max_days_ahead: 365,
    max_adults: 6,
    max_children: 4,
    late_cancellation_rule: "no_refund",
    late_cancellation_percent: 100,
    auto_approve_extensions: false,
    extension_payment_expiry_minutes: 120,
    early_departure_refund_policy: "non_refundable",
    early_departure_auto_refund: false,
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await apiRequest<BookingSettings>("/manager/booking-settings");
      setForm(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load booking settings");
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
    setToast(null);
    try {
      const res = await apiRequest<BookingSettings>("/manager/booking-settings", {
        method: "PUT",
        body: JSON.stringify(form),
      });
      setForm(res);
      setToast("Booking settings saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save booking settings");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      {toast && <Toast message={toast} />}

      <div>
        <h1 className="font-display text-3xl font-semibold text-navy-950">Booking Settings</h1>
        <p className="mt-1 text-sm text-muted">
          Configure hold duration, cancellation policy, taxes, fees, and stay limits.
        </p>
      </div>

      {error && (
        <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      {loading ? (
        <Card>Loading booking settings...</Card>
      ) : (
        <form onSubmit={(e) => void handleSave(e)} className="space-y-6">
          <Card className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <Input
                label="Hold duration (minutes)"
                type="number"
                min={1}
                max={120}
                value={form.hold_minutes}
                onChange={(e) => setForm((p) => ({ ...p, hold_minutes: Number(e.target.value) }))}
              />
              <Input
                label="Free cancellation window (hours)"
                type="number"
                min={0}
                max={720}
                value={form.free_cancellation_hours}
                onChange={(e) =>
                  setForm((p) => ({ ...p, free_cancellation_hours: Number(e.target.value) }))
                }
              />
              <Input
                label="Max days ahead"
                type="number"
                min={1}
                max={730}
                value={form.max_days_ahead}
                onChange={(e) => setForm((p) => ({ ...p, max_days_ahead: Number(e.target.value) }))}
              />
              <Input
                label="Minimum nights"
                type="number"
                min={1}
                max={30}
                value={form.min_nights}
                onChange={(e) => setForm((p) => ({ ...p, min_nights: Number(e.target.value) }))}
              />
              <Input
                label="Maximum nights"
                type="number"
                min={1}
                max={90}
                value={form.max_nights}
                onChange={(e) => setForm((p) => ({ ...p, max_nights: Number(e.target.value) }))}
              />
              <div className="grid grid-cols-2 gap-2">
                <Input
                  label="Max adults"
                  type="number"
                  min={1}
                  max={20}
                  value={form.max_adults}
                  onChange={(e) => setForm((p) => ({ ...p, max_adults: Number(e.target.value) }))}
                />
                <Input
                  label="Max children"
                  type="number"
                  min={0}
                  max={20}
                  value={form.max_children}
                  onChange={(e) => setForm((p) => ({ ...p, max_children: Number(e.target.value) }))}
                />
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-medium text-navy-950">
                  Late cancellation rule
                </label>
                <select
                  value={form.late_cancellation_rule}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      late_cancellation_rule: e.target.value as BookingSettings["late_cancellation_rule"],
                    }))
                  }
                  className="w-full rounded-xl border border-navy-950/15 bg-white px-3 py-2.5 text-sm text-navy-950 focus:border-gold-500 focus:outline-none"
                >
                  <option value="no_refund">No refund</option>
                  <option value="first_night_retained">First night retained</option>
                  <option value="percentage_retained">Percentage retained</option>
                </select>
              </div>
              {form.late_cancellation_rule === "percentage_retained" && (
                <Input
                  label="Percentage retained (%)"
                  type="number"
                  min={0}
                  max={100}
                  value={form.late_cancellation_percent}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      late_cancellation_percent: Number(e.target.value) || 0,
                    }))
                  }
                />
              )}
            </div>
          </Card>

          <Card className="space-y-4">
            <h3 className="text-sm font-semibold text-navy-950">Stay Extensions & Early Departure</h3>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="flex items-center justify-between gap-3 rounded-xl border border-line bg-sand/30 px-3 py-2 text-xs text-ink">
                <span>Auto-approve same-room extensions</span>
                <input
                  type="checkbox"
                  checked={Boolean(form.auto_approve_extensions)}
                  onChange={(e) =>
                    setForm((p) => ({ ...p, auto_approve_extensions: e.target.checked }))
                  }
                />
              </label>
              <Input
                label="Extension payment expiry (minutes)"
                type="number"
                min={15}
                max={1440}
                value={form.extension_payment_expiry_minutes ?? 120}
                onChange={(e) =>
                  setForm((p) => ({
                    ...p,
                    extension_payment_expiry_minutes: Number(e.target.value) || 120,
                  }))
                }
              />
              <div>
                <label className="mb-1 block text-xs font-medium text-muted">
                  Early departure unused nights policy
                </label>
                <select
                  className="w-full rounded-xl border border-line bg-white px-3 py-2 text-sm text-ink"
                  value={form.early_departure_refund_policy || "non_refundable"}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      early_departure_refund_policy: e.target.value as "non_refundable" | "refund_on_request",
                    }))
                  }
                >
                  <option value="non_refundable">Unused nights non-refundable</option>
                  <option value="refund_on_request">Refund on request (manager approval)</option>
                </select>
              </div>
              <label className="flex items-center justify-between gap-3 rounded-xl border border-line bg-sand/30 px-3 py-2 text-xs text-ink">
                <span>Auto-refund unused nights on early departure</span>
                <input
                  type="checkbox"
                  checked={Boolean(form.early_departure_auto_refund)}
                  onChange={(e) =>
                    setForm((p) => ({ ...p, early_departure_auto_refund: e.target.checked }))
                  }
                />
              </label>
            </div>
          </Card>

          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-display text-xl font-semibold text-navy-950">Taxes &amp; Fees</h2>
                <p className="text-xs text-muted">
                  Only the percentage lines and per-night fee you enter here are added to totals.
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={() =>
                  setForm((p) => ({
                    ...p,
                    tax_lines: [...p.tax_lines, { name: "", percent: 0 }],
                  }))
                }
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Add tax line</span>
              </Button>
            </div>

            {form.tax_lines.length > 0 && (
              <div className="space-y-2">
                {form.tax_lines.map((line, idx) => (
                  <div key={idx} className="flex flex-wrap items-end gap-2">
                    <div className="min-w-[180px] flex-1">
                      <Input
                        label="Tax / Fee name"
                        required
                        value={line.name}
                        onChange={(e) =>
                          setForm((p) => ({
                            ...p,
                            tax_lines: p.tax_lines.map((t, i) =>
                              i === idx ? { ...t, name: e.target.value } : t,
                            ),
                          }))
                        }
                        placeholder="VAT"
                      />
                    </div>
                    <div className="w-28">
                      <Input
                        label="Percent (%)"
                        type="number"
                        step="0.01"
                        min={0}
                        max={100}
                        value={line.percent}
                        onChange={(e) =>
                          setForm((p) => ({
                            ...p,
                            tax_lines: p.tax_lines.map((t, i) =>
                              i === idx ? { ...t, percent: Number(e.target.value) } : t,
                            ),
                          }))
                        }
                      />
                    </div>
                    <button
                      type="button"
                      aria-label="Remove tax line"
                      onClick={() =>
                        setForm((p) => ({
                          ...p,
                          tax_lines: p.tax_lines.filter((_, i) => i !== idx),
                        }))
                      }
                      className="mb-1 rounded-full p-2 text-danger hover:bg-danger/10"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div className="grid gap-4 border-t border-line pt-4 sm:grid-cols-2">
              <Input
                label="Per-night fee name (optional)"
                value={form.per_night_fee_name}
                onChange={(e) => setForm((p) => ({ ...p, per_night_fee_name: e.target.value }))}
                placeholder="Tourism Dirham"
              />
              <Input
                label="Per-night fee amount"
                type="number"
                step="0.01"
                min={0}
                max={5000}
                value={form.per_night_fee_amount}
                onChange={(e) =>
                  setForm((p) => ({ ...p, per_night_fee_amount: Number(e.target.value) }))
                }
              />
            </div>

            <div className="flex justify-end">
              <Button type="submit" disabled={saving}>
                {saving ? "Saving..." : "Save booking settings"}
              </Button>
            </div>
          </Card>
        </form>
      )}
    </div>
  );
}

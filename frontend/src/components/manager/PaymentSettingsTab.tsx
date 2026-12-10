import { Lock, Save } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input, Skeleton, Toast } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";

interface PaymentSettings {
  pay_now_enabled: boolean;
  pay_at_hotel_enabled: boolean;
  charge_rule: "full" | "first_night" | "percentage";
  charge_percent: number;
  demo_exchange_rate: number;
  live_payments_enabled: boolean;
  mode: string;
}

/**
 * Manager Payment Settings tab: Pay now / Pay at hotel toggles, charge rule, demo FX rate, and TEST mode lock.
 */
export function PaymentSettingsTab() {
  const [settings, setSettings] = useState<PaymentSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await apiRequest<PaymentSettings>("/manager/payment-settings");
      setSettings(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load payment settings");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleSave() {
    if (!settings) return;
    setSaving(true);
    setError(null);
    try {
      const res = await apiRequest<PaymentSettings>("/manager/payment-settings", {
        method: "PUT",
        body: JSON.stringify({
          pay_now_enabled: settings.pay_now_enabled,
          pay_at_hotel_enabled: settings.pay_at_hotel_enabled,
          charge_rule: settings.charge_rule,
          charge_percent: settings.charge_percent,
          demo_exchange_rate: settings.demo_exchange_rate,
        }),
      });
      setSettings(res);
      setToast("Payment settings saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save payment settings");
    } finally {
      setSaving(false);
    }
  }

  if (loading || !settings) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-72 w-full rounded-2xl" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {toast && <Toast message={toast} />}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-semibold text-navy-950">Payment Settings</h1>
          <p className="mt-1 text-sm text-muted">
            Configure online Cashfree Payment Links, pay-at-hotel, charge rules, and demo INR rate.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone="warning">MODE: {settings.mode}</Badge>
          <span className="inline-flex items-center gap-1 rounded-full border border-gold-500/30 bg-sand/50 px-3 py-1 text-xs text-muted">
            <Lock className="h-3 w-3 text-gold-500" />
            Live payments locked
          </span>
        </div>
      </div>

      {error && (
        <Card className="border-danger/40 bg-danger/10 p-4 text-xs text-danger">{error}</Card>
      )}

      <Card className="space-y-5 p-6">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="flex cursor-pointer items-center justify-between rounded-xl border border-gold-500/20 bg-sand/50 p-4">
            <div>
              <div className="text-sm font-semibold text-navy-950">Pay now (Cashfree)</div>
              <div className="text-xs text-muted">Allow guests to pay online during their hold</div>
            </div>
            <input
              type="checkbox"
              checked={settings.pay_now_enabled}
              onChange={(e) => setSettings({ ...settings, pay_now_enabled: e.target.checked })}
              className="h-4 w-4 accent-gold-500"
            />
          </label>

          <label className="flex cursor-pointer items-center justify-between rounded-xl border border-gold-500/20 bg-sand/50 p-4">
            <div>
              <div className="text-sm font-semibold text-navy-950">Pay at hotel</div>
              <div className="text-xs text-muted">Allow confirming held rooms without online payment</div>
            </div>
            <input
              type="checkbox"
              checked={settings.pay_at_hotel_enabled}
              onChange={(e) =>
                setSettings({ ...settings, pay_at_hotel_enabled: e.target.checked })
              }
              className="h-4 w-4 accent-gold-500"
            />
          </label>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-navy-950">
              Online charge rule
            </label>
            <select
              value={settings.charge_rule}
              onChange={(e) =>
                setSettings({
                  ...settings,
                  charge_rule: e.target.value as PaymentSettings["charge_rule"],
                })
              }
              className="w-full rounded-xl border border-navy-950/15 bg-white px-3 py-2.5 text-sm text-navy-950 focus:border-gold-500 focus:outline-none"
            >
              <option value="full">Full amount (100%)</option>
              <option value="first_night">First night only</option>
              <option value="percentage">Custom percentage</option>
            </select>
          </div>

          {settings.charge_rule === "percentage" && (
            <Input
              label="Charge percentage (%)"
              type="number"
              min={1}
              max={100}
              value={settings.charge_percent}
              onChange={(e) =>
                setSettings({ ...settings, charge_percent: Number(e.target.value) || 1 })
              }
            />
          )}

          <Input
            label="Demo exchange rate to INR (demo only)"
            type="number"
            min={1}
            max={1000}
            step="0.1"
            value={settings.demo_exchange_rate}
            onChange={(e) =>
              setSettings({ ...settings, demo_exchange_rate: Number(e.target.value) || 23 })
            }
          />
        </div>

        <div className="flex justify-end">
          <Button disabled={saving} onClick={() => void handleSave()}>
            <Save className="h-4 w-4" />
            <span>{saving ? "Saving..." : "Save payment settings"}</span>
          </Button>
        </div>
      </Card>
    </div>
  );
}

"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/kt/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";

type Cycle = { id: string; crop_name: string; farm_name: string; status: string };
type Avail = { id: string; crop_name: string; expected_from: string; expected_to: string; quantity_estimate: string; unit_code: string; status: string };
type Opp = {
  id: string;
  overall_score: string;
  factors: Array<{ factor: string; explanation: string }>;
  requirement: { business_name: string; crop_name: string; quantity: string; unit_code: string; period_start: string; period_end: string } | null;
};

export default function FarmerOpportunitiesPage() {
  const [cycles, setCycles] = useState<Cycle[]>([]);
  const [avails, setAvails] = useState<Avail[]>([]);
  const [opps, setOpps] = useState<Opp[]>([]);
  const [units, setUnits] = useState<Array<{ id: number; code: string; kind: string; confirmed: boolean }>>([]);

  const [cycleId, setCycleId] = useState("");
  const [unitId, setUnitId] = useState<number | "">("");
  const [qty, setQty] = useState("500");
  const [from, setFrom] = useState(() => new Date().toISOString().slice(0, 10));
  const [to, setTo] = useState(() => new Date(Date.now() + 20 * 86400000).toISOString().slice(0, 10));
  const [editing, setEditing] = useState<string | null>(null);
  const [savingEstimate, setSavingEstimate] = useState(false);

  const load = useCallback(async () => {
    try {
      const [c, a, o, u] = await Promise.all([
        api<Cycle[]>("/crop-cycles"),
        api<Avail[]>("/availability/mine"),
        api<Opp[]>("/opportunities"),
        api<Array<{ id: number; code: string; kind: string; confirmed: boolean }>>("/ref/units"),
      ]);
      setCycles(c);
      setAvails(a);
      setOpps(o);
      const tu = u.filter((x) => x.confirmed && (x.kind === "mass" || x.kind === "count"));
      setUnits(tu);
      if (c.length > 0 && !cycleId) setCycleId(c[0].id);
      if (tu.length > 0 && unitId === "") setUnitId((tu.find((x) => x.code === "KG") ?? tu[0]).id);
    } catch {
      toast.error("Could not load opportunities.");
    }
  }, [cycleId, unitId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function publish(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api(`/crop-cycles/${cycleId}/availability`, {
        method: "POST",
        json: {
          expected_from: from,
          expected_to: to,
          quantity_estimate: Number(qty),
          quantity_unit_id: Number(unitId),
          publish: true,
        },
      });
      toast.success("Availability published.");
      await load();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not publish availability.");
    }
  }

  async function reviseEstimate(e: React.FormEvent<HTMLFormElement>, id: string) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    setSavingEstimate(true);
    try {
      await api(`/availability/${id}`, { method: "PATCH", json: {
        quantity_estimate: fields.get("quantity"),
        expected_from: fields.get("from"),
        expected_to: fields.get("to"),
      } });
      setEditing(null);
      await load();
      toast.success("Harvest estimate updated.");
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not update the estimate.");
    } finally {
      setSavingEstimate(false);
    }
  }

  return (
    <>
      <PageHeader title="Buyer opportunities & supply" eyebrow="Upcoming supply" />
      <Card>
        <CardTitle>Publish upcoming crop availability</CardTitle>
        <form onSubmit={publish} className="mt-3 grid gap-3 sm:grid-cols-5">
          <div>
            <Label>Crop cycle</Label>
            <select className="h-11 w-full rounded-[10px] border border-border-strong bg-white px-3 text-sm" value={cycleId} onChange={(e) => setCycleId(e.target.value)} required>
              {cycles.map((c) => <option key={c.id} value={c.id}>{c.crop_name} ({c.farm_name})</option>)}
            </select>
          </div>
          <div>
            <Label>Est. quantity</Label>
            <Input type="number" step="0.01" min="1" value={qty} onChange={(e) => setQty(e.target.value)} required />
          </div>
          <div>
            <Label>Unit</Label>
            <select className="h-11 w-full rounded-[10px] border border-border-strong bg-white px-3 text-sm" value={unitId} onChange={(e) => setUnitId(Number(e.target.value))}>
              {units.map((u) => <option key={u.id} value={u.id}>{u.code}</option>)}
            </select>
          </div>
          <div>
            <Label>From</Label>
            <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} required />
          </div>
          <div>
            <Label>To</Label>
            <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} required />
          </div>
          <div className="sm:col-span-5">
            <Button type="submit">Publish availability</Button>
          </div>
        </form>
      </Card>

      {avails.length > 0 && (
        <Card>
          <CardTitle>My published availability</CardTitle>
          <div className="mt-3 divide-y divide-border-subtle">
            {avails.map((a) => (
              <div key={a.id} className="grid gap-2 py-2.5 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span>{a.crop_name} · Est. {a.quantity_estimate} {a.unit_code} ({a.expected_from} to {a.expected_to})</span>
                  <Badge tone="success">{a.status}</Badge>
                </div>
                {a.status === "published" && (editing === a.id ? (
                  <form className="grid gap-2 sm:grid-cols-3" onSubmit={(e) => reviseEstimate(e, a.id)}>
                    <label>Estimated quantity ({a.unit_code})<Input name="quantity" type="number" step="0.001" min="0.001" defaultValue={a.quantity_estimate} required /></label>
                    <label>Harvest from<Input name="from" type="date" defaultValue={a.expected_from} required /></label>
                    <label>Harvest by<Input name="to" type="date" defaultValue={a.expected_to} required /></label>
                    <div className="flex gap-2 sm:col-span-3">
                      <Button size="sm" type="submit" disabled={savingEstimate}>Save estimate</Button>
                      <Button size="sm" type="button" variant="ghost" disabled={savingEstimate} onClick={() => setEditing(null)}>Cancel</Button>
                    </div>
                  </form>
                ) : <Button size="sm" variant="secondary" className="w-fit" disabled={savingEstimate}
                  onClick={() => setEditing(a.id)}>Revise estimate</Button>)}
              </div>
            ))}
          </div>
        </Card>
      )}

      {opps.length > 0 && (
        <Card>
          <CardTitle>Matching buyer requirements</CardTitle>
          <div className="mt-3 space-y-3">
            {opps.map((o) => (
              <div key={o.id} className="rounded-lg bg-cream-50 p-3 text-sm">
                <div className="flex justify-between font-semibold">
                  <span>{o.requirement?.business_name} wants {o.requirement?.quantity} {o.requirement?.unit_code} {o.requirement?.crop_name}</span>
                  <Badge tone="success">Score {Math.round(Number(o.overall_score) * 100)}%</Badge>
                </div>
                <ul className="mt-1 text-xs text-charcoal-600">
                  {o.factors.map((f) => <li key={f.factor}>• {f.explanation}</li>)}
                </ul>
              </div>
            ))}
          </div>
        </Card>
      )}
    </>
  );
}

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/kt/page-header";
import { EmptyState } from "@/components/kt/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";

type Avail = {
  id: string;
  crop_id: number;
  crop_name: string;
  farmer_name: string | null;
  expected_from: string;
  expected_to: string;
  quantity_estimate: string;
  quantity_unit_id: number;
  unit_code: string;
  grade: string | null;
  location_label: string;
  expected_price_per_unit: string | null;
};

export default function BuyerDiscoverPage() {
  const [items, setItems] = useState<Avail[]>([]);
  const [offerTarget, setOfferTarget] = useState<Avail | null>(null);
  const [qty, setQty] = useState("");
  const [price, setPrice] = useState("");
  const [sending, setSending] = useState(false);
  const offerForm = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (offerTarget) {
      offerForm.current?.scrollIntoView({ block: "center" });
      offerForm.current?.querySelector("input")?.focus({ preventScroll: true });
    }
  }, [offerTarget]);

  const load = useCallback(async () => {
    try {
      setItems(await api<Avail[]>("/discover/availability"));
    } catch {
      toast.error("Could not load available crops.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function sendOffer(e: React.FormEvent) {
    e.preventDefault();
    if (!offerTarget) return;
    const fields = new FormData(e.currentTarget as HTMLFormElement);
    setSending(true);
    try {
      await api("/offers", {
        method: "POST",
        json: {
          availability_id: offerTarget.id,
          crop_id: offerTarget.crop_id,
          quantity: Number(qty),
          unit_id: offerTarget.quantity_unit_id,
          price_per_unit: Number(price),
          price_unit_id: offerTarget.quantity_unit_id,
          delivery_from: fields.get("from"),
          delivery_to: fields.get("to"),
          delivery_terms: String(fields.get("terms")).trim(),
          quality_terms: String(fields.get("quality")).trim() || undefined,
        },
      });
      toast.success("Offer sent to farmer.");
      setOfferTarget(null);
      setQty("");
      setPrice("");
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not send offer.");
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <PageHeader title="Discover upcoming crops" eyebrow="Published availability" />
      {offerTarget && (
        <Card>
          <CardTitle>Make offer for {offerTarget.crop_name}</CardTitle>
          <form ref={offerForm} key={offerTarget.id} onSubmit={sendOffer} className="mt-3 grid gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="offer-quantity">Quantity ({offerTarget.unit_code})</Label>
              <Input id="offer-quantity" type="number" step="0.01" min="0.01" value={qty} onChange={(e) => setQty(e.target.value)} required />
            </div>
            <div>
              <Label htmlFor="offer-price">Price per {offerTarget.unit_code} (INR)</Label>
              <Input id="offer-price" type="number" step="0.01" min="0.01" value={price} onChange={(e) => setPrice(e.target.value)} required />
            </div>
            <label>Pickup from<Input type="date" name="from" defaultValue={offerTarget.expected_from} required /></label>
            <label>Pickup by<Input type="date" name="to" defaultValue={offerTarget.expected_to} required /></label>
            <label className="sm:col-span-2">Pickup terms<Input name="terms" maxLength={500} required placeholder="Who collects the produce and where?" /></label>
            <label className="sm:col-span-2">Quality expectations (optional)<Input name="quality" maxLength={500} defaultValue={offerTarget.grade ?? ""} /></label>
            <Button type="submit" disabled={sending}>Send offer</Button>
            <Button type="button" variant="ghost" disabled={sending} onClick={() => setOfferTarget(null)}>
              Cancel
            </Button>
          </form>
        </Card>
      )}
      {items.length === 0 ? (
        <Card>
          <EmptyState title="No published supply yet" body="Farmer crop availabilities will appear here as they are published." />
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((a) => (
            <Card key={a.id}>
              <div className="flex items-center justify-between">
                <Badge tone="success">{a.location_label}</Badge>
                {a.grade && <Badge tone="neutral">Grade {a.grade}</Badge>}
              </div>
              <CardTitle className="mt-2">{a.crop_name}</CardTitle>
              <p className="mt-1 text-sm text-charcoal-600">
                Est. {a.quantity_estimate} {a.unit_code} · {a.expected_from} to {a.expected_to}
              </p>
              {a.farmer_name && <p className="text-xs text-charcoal-500">Farmer: {a.farmer_name}</p>}
              <Button size="sm" className="mt-3" disabled={sending} onClick={() => {
                setQty(a.quantity_estimate);
                setPrice(a.expected_price_per_unit ?? "");
                setOfferTarget(a);
              }}>
                Make offer
              </Button>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}

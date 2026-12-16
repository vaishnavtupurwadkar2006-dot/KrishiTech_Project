"use client";

import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";

type Terms = {
  quantity: string;
  unit_id: number;
  unit_code: string;
  price_per_unit: string;
  price_unit_id: number;
  price_unit_code: string;
  delivery_from: string;
  delivery_to: string;
  delivery_terms: string | null;
  quality_terms: string | null;
  message: string | null;
};

export type OfferTermsData = Terms & {
  id: string;
  current_round: number;
  order_id: string | null;
  counter_offers: (Terms & { round_no: number })[];
};

export function latestTerms(offer: OfferTermsData) {
  return offer.counter_offers.find((counter) => counter.round_no === offer.current_round) ?? offer;
}

export function OfferTerms({ offer, canRespond, reload, actions }: {
  offer: OfferTermsData;
  canRespond: boolean;
  reload: () => void;
  actions: ReactNode;
}) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const terms = latestTerms(offer);
  const previous = offer.current_round > 0
    ? offer.counter_offers.find((counter) => counter.round_no === offer.current_round - 1) ?? offer
    : null;

  return (
    <div className="mt-3 grid gap-2 text-sm">
      <p>Pickup or delivery: {terms.delivery_from} to {terms.delivery_to}</p>
      {terms.delivery_terms && <p className="break-words">{terms.delivery_terms}</p>}
      {terms.quality_terms && <p>Quality: {terms.quality_terms}</p>}
      {terms.message && <p className="break-words">Message: {terms.message}</p>}
      {previous && (
        <details>
          <summary className="cursor-pointer">Previous proposal</summary>
          <p>{previous.quantity} {previous.unit_code} · INR {previous.price_per_unit}/{previous.price_unit_code}</p>
          <p>{previous.delivery_from} to {previous.delivery_to}</p>
          {previous.delivery_terms && <p className="break-words">{previous.delivery_terms}</p>}
          {previous.quality_terms && <p>Quality: {previous.quality_terms}</p>}
        </details>
      )}
      {canRespond && (editing ? (
        <form className="grid max-w-lg gap-2" onSubmit={async (event) => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          setSaving(true);
          try {
            await api(`/offers/${offer.id}/counter`, { method: "POST", json: {
              quantity: fields.get("quantity"), unit_id: terms.unit_id,
              price_per_unit: fields.get("price"), price_unit_id: terms.price_unit_id,
              delivery_from: fields.get("from"), delivery_to: fields.get("to"),
              delivery_terms: fields.get("terms"), quality_terms: fields.get("quality"),
              message: String(fields.get("message")).trim() || undefined,
            } });
            setEditing(false);
            reload();
            toast.success("Counteroffer sent.");
          } catch (err) {
            toast.error(err instanceof ApiError ? err.message : "Could not send counteroffer.");
          } finally {
            setSaving(false);
          }
        }}>
          <label>Quantity ({terms.unit_code})<Input type="number" name="quantity" defaultValue={terms.quantity} min="0.001" step="0.001" required /></label>
          <label>INR per {terms.price_unit_code}<Input type="number" name="price" defaultValue={terms.price_per_unit} min="0.01" step="0.01" required /></label>
          <label>Pickup from<Input type="date" name="from" defaultValue={terms.delivery_from} required /></label>
          <label>Pickup by<Input type="date" name="to" defaultValue={terms.delivery_to} required /></label>
          <label>Pickup terms<Input name="terms" defaultValue={terms.delivery_terms ?? ""} maxLength={500} required /></label>
          <label>Quality expectations (optional)<Input name="quality" defaultValue={terms.quality_terms ?? ""} maxLength={500} /></label>
          <label>Reason for counteroffer (optional)<Input name="message" maxLength={1000} /></label>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={saving}>Send counteroffer</Button>
            <Button type="button" variant="ghost" disabled={saving} onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <div className="grid gap-2 sm:flex sm:flex-wrap">
          {actions}
          <Button variant="secondary" onClick={() => setEditing(true)}>Counteroffer</Button>
        </div>
      ))}
    </div>
  );
}

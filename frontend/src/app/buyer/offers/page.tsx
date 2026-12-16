"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { toast } from "sonner";

import { PageHeader } from "@/components/kt/page-header";
import { latestTerms, OfferTerms, type OfferTermsData } from "@/components/kt/offer-terms";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { api, ApiError } from "@/lib/api";

type OfferItem = OfferTermsData & {
  id: string;
  farmer_name: string;
  crop_name: string;
  quantity: string;
  unit_code: string;
  price_per_unit: string;
  status: string;
  awaiting_party: string | null;
  current_round: number;
};

export default function BuyerOffersPage() {
  const [offers, setOffers] = useState<OfferItem[]>([]);
  const [responding, setResponding] = useState(false);
  const load = useCallback(() => {
    api<OfferItem[]>("/offers").then(setOffers).catch(() => toast.error("Could not load offers."));
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  async function act(offer: OfferItem, action: "accept" | "reject") {
    setResponding(true);
    try {
      const query = action === "accept" ? `?expected_round=${offer.current_round}` : "";
      await api(`/offers/${offer.id}/${action}${query}`, { method: "POST" });
      toast.success(action === "accept" ? "Offer accepted. Order created." : "Offer rejected.");
      load();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Action failed.");
      load();
    } finally {
      setResponding(false);
    }
  }

  return (
    <>
      <PageHeader title="Enquiries & offers" eyebrow="Negotiations" />
      <div className="grid gap-4">
        {offers.map((o) => {
          const terms = latestTerms(o);
          return (
          <Card key={o.id}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>{o.crop_name} · {terms.quantity} {terms.unit_code} · INR {terms.price_per_unit}/{terms.price_unit_code}</CardTitle>
                <p className="text-sm text-charcoal-600">Farmer: {o.farmer_name} · Round {o.current_round}</p>
              </div>
              <div className="flex items-center gap-2">
                <Badge tone="neutral">{o.status}</Badge>
              </div>
            </div>
            {o.awaiting_party && (
              <p className="text-sm font-medium">{o.awaiting_party === "buyer"
                ? "Your turn to respond" : "Waiting for the farmer to respond"}</p>
            )}
            <OfferTerms key={o.current_round} offer={o} canRespond={o.awaiting_party === "buyer"} reload={load}
              actions={<>
                <Button disabled={responding} onClick={() => act(o, "accept")}>Accept and create order</Button>
                <Button disabled={responding} variant="ghost" onClick={() => act(o, "reject")}>Reject</Button>
              </>} />
            {o.order_id && <Link className="mt-2 inline-block text-sm underline" href={`/buyer/orders#${o.order_id}`}>View order</Link>}
          </Card>
          );
        })}
      </div>
    </>
  );
}

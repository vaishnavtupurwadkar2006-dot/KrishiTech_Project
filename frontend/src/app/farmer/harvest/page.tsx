"use client";

import { Package } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/kt/page-header";
import { EmptyState } from "@/components/kt/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";

type Lot = {
  id: string;
  lot_code: string;
  crop_name: string;
  harvest_date: string;
  actual_quantity: string;
  reserved_quantity: string;
  available_quantity: string;
  unit_code: string;
  grade: string | null;
  status: string;
};

export default function FarmerHarvestLotsPage() {
  const [lots, setLots] = useState<Lot[]>([]);

  useEffect(() => {
    api<Lot[]>("/produce-lots")
      .then(setLots)
      .catch(() => toast.error("Could not load produce lots."));
  }, []);

  return (
    <>
      <PageHeader title="Harvest & produce lots" eyebrow="Actual stock" />
      <Link href="/farmer/orders" className="text-sm underline">View orders to allocate produce</Link>
      {lots.length === 0 ? (
        <Card>
          <EmptyState
            icon={<Package className="size-6" />}
            title="No produce lots yet"
            body="Produce lots are created when you record a harvest event on a crop cycle."
          />
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {lots.map((l) => (
            <Card key={l.id}>
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs text-charcoal-600">{l.lot_code}</span>
                <Badge tone={l.status === "available" ? "success" : "neutral"}>{l.status.replace(/_/g, " ")}</Badge>
              </div>
              <CardTitle className="mt-2">{l.crop_name}</CardTitle>
              <p className="mt-1 text-sm text-charcoal-600">
                Harvested {l.harvest_date} {l.grade ? `· Grade ${l.grade}` : ""}
              </p>
              <p className="mt-2 text-sm font-semibold text-forest-700">
                {l.available_quantity} / {l.actual_quantity} {l.unit_code} available
              </p>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}

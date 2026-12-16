"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/kt/page-header";
import { OrderPickup, OrderSummary, type PickupOrder } from "@/components/kt/order-pickup";
import { Badge } from "@/components/ui/badge";
import { Card, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";

type OrderItem = PickupOrder & {
  id: string;
  order_number: string;
  farmer_name: string;
  crop_name: string;
  agreed_total: string;
};

export default function BuyerOrdersPage() {
  const [orders, setOrders] = useState<OrderItem[]>([]);
  const load = useCallback(() => {
    return api<OrderItem[]>("/orders").then(setOrders).catch(() => { toast.error("Could not load orders."); });
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  return (
    <>
      <PageHeader title="Procurement orders" eyebrow="Fulfilment" />
      <div className="grid gap-4">
        {orders.map((o) => (
          <Card key={o.id} id={o.id}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="font-mono text-xs text-charcoal-500">{o.order_number}</p>
                <CardTitle>{o.crop_name}</CardTitle>
                <p className="text-sm text-charcoal-600">Farmer: {o.farmer_name} · Agreed total INR {o.agreed_total}</p>
              </div>
              <div className="flex items-center gap-2">
                <Badge tone={o.status === "cancelled" ? "neutral" : "success"}>{o.status.replace(/_/g, " ")}</Badge>
              </div>
            </div>
            <OrderSummary order={o} role="buyer" />
            <OrderPickup order={o} role="buyer" reload={load} />
          </Card>
        ))}
      </div>
    </>
  );
}

"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { toast } from "sonner";

import { PageHeader } from "@/components/kt/page-header";
import { OrderPickup, OrderSummary, remainingQuantity, type PickupOrder } from "@/components/kt/order-pickup";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";

type OrderItem = PickupOrder & {
  id: string;
  order_number: string;
  buyer_name: string;
  crop_name: string;
  crop_id: number;
  crop_cycle_id: string | null;
  agreed_total: string;
  allocations: { id: string; lot_id: string; quantity: string; status: string }[];
};
type LotItem = { id: string; crop_id: number; lot_code: string; available_quantity: string; unit_code: string; grade: string | null };

export default function FarmerOrdersPage() {
  const [orders, setOrders] = useState<OrderItem[]>([]);
  const [lots, setLots] = useState<LotItem[]>([]);
  const [allocLot, setAllocLot] = useState<Record<string, string>>({});
  const [allocQty, setAllocQty] = useState<Record<string, string>>({});
  const [busyOrder, setBusyOrder] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [o, l] = await Promise.all([api<OrderItem[]>("/orders"), api<LotItem[]>("/produce-lots")]);
      setOrders(o);
      setLots(l);
    } catch {
      toast.error("Could not load orders.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function allocate(orderId: string, lotId: string) {
    const qty = allocQty[orderId];
    if (!lotId || !qty) {
      toast.error("Select a lot and enter quantity.");
      return;
    }
    setBusyOrder(orderId);
    try {
      await api(`/orders/${orderId}/allocations`, { method: "POST", json: { lot_id: lotId, quantity: qty } });
      setAllocQty((previous) => ({ ...previous, [orderId]: "" }));
      toast.success("Lot allocated.");
      await load();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not allocate lot.");
    } finally {
      setBusyOrder(null);
    }
  }

  async function updateOrder(orderId: string, path: string, status?: string) {
    setBusyOrder(orderId);
    try {
      await api(path, { method: "POST", json: status ? { status } : undefined });
      toast.success("Order updated.");
      await load();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not update order.");
    } finally {
      setBusyOrder(null);
    }
  }

  return (
    <>
      <PageHeader title="Orders & fulfilment" eyebrow="Procurement orders" />
      <div className="grid gap-4">
        {orders.map((o) => {
          const eligibleLots = lots.filter((lot) => lot.crop_id === o.crop_id && Number(lot.available_quantity) > 0);
          const selectedLot = eligibleLots.find((lot) => lot.id === allocLot[o.id]) ?? eligibleLots[0];
          const needsLots = o.status === "confirmed" || o.status === "partially_allocated";
          const pendingQuantityChange = o.change_requests.some((request) =>
            request.status === "pending" && request.change_type !== "extend_delivery_window");
          const remaining = remainingQuantity(o);
          return (
          <Card key={o.id} id={o.id}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="font-mono text-xs text-charcoal-500">{o.order_number}</p>
                <CardTitle>{o.crop_name}</CardTitle>
                <p className="text-sm text-charcoal-600">Buyer: {o.buyer_name} · Agreed total INR {o.agreed_total}</p>
              </div>
              <div className="flex items-center gap-2">
                <Badge tone={o.status === "cancelled" ? "neutral" : "success"}>{o.status.replace(/_/g, " ")}</Badge>
              </div>
            </div>
            <OrderSummary order={o} role="farmer" />
            {o.status === "allocated" && <Button className="sm:w-fit" disabled={busyOrder !== null} onClick={() => updateOrder(o.id, `/orders/${o.id}/status`, "ready_for_pickup")}>Mark ready for pickup</Button>}
            {o.status === "ready_for_pickup" && <Button className="sm:w-fit" disabled={busyOrder !== null} onClick={() => updateOrder(o.id, `/orders/${o.id}/status`, "in_transit")}>Record handover ({o.allocated_quantity} {o.unit_code})</Button>}
            {needsLots && selectedLot && !pendingQuantityChange && (
              <div className="grid gap-2 border-t border-border-subtle pt-3 sm:flex sm:flex-wrap sm:items-center">
                <p className="w-full text-sm">Still needed: {remaining} {o.unit_code}</p>
                <select
                  className="h-11 min-w-0 rounded-lg border border-border-strong bg-white px-2 text-sm"
                  aria-label="Harvest lot"
                  value={selectedLot.id}
                  onChange={(e) => setAllocLot((p) => ({ ...p, [o.id]: e.target.value }))}
                >
                  {eligibleLots.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.lot_code}{l.grade && ` · Grade ${l.grade}`} · {l.available_quantity} {l.unit_code} available
                    </option>
                  ))}
                </select>
                <Input
                  type="number"
                  step="0.001"
                  min="0.001"
                  aria-label={`Quantity in ${selectedLot.unit_code}`}
                  placeholder={selectedLot.unit_code}
                  className="sm:w-28"
                  value={allocQty[o.id] ?? ""}
                  onChange={(e) => setAllocQty((p) => ({ ...p, [o.id]: e.target.value }))}
                />
                {selectedLot.unit_code === o.unit_code && remaining <= Number(selectedLot.available_quantity) && (
                  <Button variant="ghost" onClick={() => setAllocQty((p) => ({ ...p, [o.id]: String(remaining) }))}>Fill remaining</Button>
                )}
                <Button variant="secondary" disabled={busyOrder !== null || !(Number(allocQty[o.id]) > 0)}
                  onClick={() => allocate(o.id, selectedLot.id)}>Allocate lot</Button>
              </div>
            )}
            {o.allocations.filter((allocation) => allocation.status === "reserved").map((allocation) => {
              const lot = lots.find((item) => item.id === allocation.lot_id);
              return (
                <div key={allocation.id} className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                  <span>{lot?.lot_code ?? "Reserved lot"} · {allocation.quantity} {lot?.unit_code}</span>
                  <Button size="sm" variant="ghost" disabled={busyOrder !== null || pendingQuantityChange}
                    onClick={() => updateOrder(o.id, `/allocations/${allocation.id}/release`)}>Release lot</Button>
                </div>
              );
            })}
            {needsLots && !selectedLot && !pendingQuantityChange && (
              <p className="mt-3 text-sm">No available harvest lot for this crop.{" "}
                <Link className="underline" href={o.crop_cycle_id ? `/farmer/crops/${o.crop_cycle_id}` : "/farmer/crops"}>
                  Record a harvest
                </Link>
              </p>
            )}
            <OrderPickup order={o} role="farmer" reload={load} />
          </Card>
          );
        })}
      </div>
    </>
  );
}

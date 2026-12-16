"use client";

import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";

type ChangeRequest = {
  id: string;
  proposed_by: "farmer" | "buyer";
  change_type: "reduce_quantity" | "extend_delivery_window" | "cancel_remaining";
  new_quantity: string | null;
  new_delivery_to: string | null;
  reason: string;
  status: string;
};

export type PickupOrder = {
  id: string;
  delivery_from: string;
  delivery_to: string;
  delivery_terms: string | null;
  grade_requirement: string | null;
  agreed_quantity: string;
  allocated_quantity: string;
  dispatched_quantity: string;
  received_quantity: string | null;
  shortfall_quantity: string | null;
  unit_code: string;
  status: string;
  cancel_reason: string | null;
  change_requests: ChangeRequest[];
  events: { to_status: string; note: string | null }[];
};

export function remainingQuantity(order: PickupOrder) {
  return Math.max(0, Math.round((Number(order.agreed_quantity) - Number(order.allocated_quantity)) * 1000) / 1000);
}

export function OrderSummary({ order, role }: { order: PickupOrder; role: "farmer" | "buyer" }) {
  const other = role === "farmer" ? "buyer" : "farmer";
  const pending = order.change_requests.find((request) => request.status === "pending");
  const remaining = `${remainingQuantity(order)} ${order.unit_code}`;
  let nextStep: string | undefined;
  if (pending && ["confirmed", "partially_allocated", "allocated", "ready_for_pickup"].includes(order.status)) {
    nextStep = pending.proposed_by === role
      ? `Waiting for the ${other} to respond to your proposed change.`
      : `Accept or reject the ${other}’s proposed change below.`;
  } else if (order.status === "confirmed" || order.status === "partially_allocated") {
    nextStep = role === "farmer"
      ? `Allocate the remaining ${remaining} or request a change if the harvest falls short.`
      : `Waiting for the farmer to allocate the remaining ${remaining} or propose a change.`;
  } else if (order.status === "allocated") {
    nextStep = role === "farmer" ? "Mark the order ready when the produce is prepared." : "Waiting for the farmer to mark the order ready.";
  } else if (order.status === "ready_for_pickup") {
    nextStep = role === "farmer" ? "Record the handover when the produce leaves your care." : "The produce is ready. Check the agreed pickup or delivery terms below.";
  } else if (order.status === "in_transit") {
    nextStep = role === "farmer" ? "Waiting for the buyer to record receipt." : "Enter the quantity you accepted and explain any difference.";
  }
  const quantity = (value: string | null) => value === null ? "Pending" : `${value} ${order.unit_code}`;
  return (
    <div className="grid gap-2 text-sm">
      {nextStep && <p className="rounded-lg bg-cream-50 p-3"><strong>Next step.</strong> {nextStep}</p>}
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          ["Agreed", quantity(order.agreed_quantity)],
          ["Allocated", quantity(order.allocated_quantity)],
          ["Handed over", Number(order.dispatched_quantity) > 0 ? quantity(order.dispatched_quantity) : "Pending"],
          ["Accepted by buyer", quantity(order.received_quantity)],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-border-subtle p-2">
            <dt className="text-charcoal-600">{label}</dt>
            <dd className="font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function OrderPickup({ order, role, reload }: {
  order: PickupOrder;
  role: "farmer" | "buyer";
  reload: () => void | Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [changeType, setChangeType] = useState("reduce_quantity");
  const [received, setReceived] = useState("");
  const [receiptNote, setReceiptNote] = useState("");
  const pending = order.change_requests.find((request) => request.status === "pending");
  const beforeDispatch = ["confirmed", "partially_allocated", "allocated", "ready_for_pickup"].includes(order.status);
  const shortReceipt = received !== "" && Number(received) < Number(order.dispatched_quantity);
  const receipt = order.events.find((event) => event.to_status === "delivered");
  const cancelledEvent = order.events.find((event) => event.to_status === "cancelled");
  const cancelReasonText = order.cancel_reason ?? cancelledEvent?.note ?? null;

  async function submit(path: string, json?: object, onError?: (message: string) => void) {
    setBusy(true);
    try {
      await api(path, { method: "POST", json });
      setEditing(false);
      setCancelling(false);
      setCancelReason("");
      setCancelError(null);
      await reload();
      toast.success("Order updated.");
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Could not update the order.";
      onError?.(message);
      toast.error(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 grid gap-3 border-t border-border-subtle pt-3 text-sm">
      <div className="grid gap-1">
        <p>Pickup or delivery window: {order.delivery_from} to {order.delivery_to}</p>
        {order.delivery_terms && <p className="whitespace-pre-wrap break-words">{order.delivery_terms}</p>}
        {order.grade_requirement && <p>Agreed quality: {order.grade_requirement}</p>}
        {Number(order.shortfall_quantity) > 0 && (
          <p>Removed from the agreement: {order.shortfall_quantity} {order.unit_code}</p>
        )}
        {receipt?.note && <p>Receipt note: {receipt.note}</p>}
        {order.status === "cancelled" && (
          <p className="rounded-lg bg-soft-50 p-3 text-charcoal-800">
            <strong>Cancelled:</strong> {cancelReasonText || "Order cancelled."}
          </p>
        )}
      </div>
      {role === "buyer" && order.status === "in_transit" && (
        <form className="grid max-w-lg gap-2" onSubmit={(event) => {
          event.preventDefault();
          void submit(`/orders/${order.id}/status`, {
            status: "delivered", received_quantity: received, reason: receiptNote.trim() || undefined,
          });
        }}>
          <label>Accepted quantity ({order.unit_code})
            <Input type="number" min="0" max={order.dispatched_quantity} step="0.001" required
              value={received} onChange={(event) => setReceived(event.target.value)} />
          </label>
          <Button type="button" variant="secondary" disabled={busy} onClick={() => setReceived(order.dispatched_quantity)}>
            Use full handover ({order.dispatched_quantity} {order.unit_code})
          </Button>
          <label>{shortReceipt ? "Reason for receiving less" : "Receipt note (optional)"}
            <Input required={shortReceipt} maxLength={500} value={receiptNote}
              onChange={(event) => setReceiptNote(event.target.value)} />
          </label>
          <Button type="submit" disabled={busy}>Record receipt</Button>
        </form>
      )}
      {role === "buyer" && order.status === "delivered" && (
        <Button className="w-fit" disabled={busy} onClick={() => void submit(`/orders/${order.id}/status`, {
          status: "completed",
        })}>Complete order</Button>
      )}
      {beforeDispatch && pending && (
        <div className="grid gap-2">
          <p>{pending.proposed_by === role ? "Your proposal" : "Proposed change"}: {
            pending.change_type === "reduce_quantity" ? `Reduce order to ${pending.new_quantity} ${order.unit_code}`
              : pending.change_type === "extend_delivery_window" ? `Extend pickup to ${pending.new_delivery_to}`
                : "Cancel the unallocated remainder"
          }. {pending.reason}</p>
          <div className="flex flex-wrap gap-2">
            {(pending.proposed_by === role ? ["withdraw"] : ["accept", "reject"]).map((decision) => (
              <Button key={decision} size="sm" variant="secondary" disabled={busy}
                onClick={() => void submit(`/order-change-requests/${pending.id}/${decision}`)}>
                {decision === "accept" ? "Accept change" : decision === "reject" ? "Reject change" : "Withdraw request"}
              </Button>
            ))}
          </div>
        </div>
      )}
      {beforeDispatch && !pending && (
        editing ? (
          <form className="grid max-w-lg gap-2" onSubmit={(event) => {
            event.preventDefault();
            const fields = new FormData(event.currentTarget);
            void submit(`/orders/${order.id}/change-requests`, {
              change_type: changeType,
              new_quantity: changeType === "reduce_quantity" ? fields.get("quantity") : undefined,
              new_delivery_to: changeType === "extend_delivery_window" ? fields.get("date") : undefined,
              reason: String(fields.get("reason")).trim(),
            });
          }}>
            <label>Change
              <select className="block w-full rounded-lg border border-border-strong bg-white p-2"
                value={changeType} onChange={(event) => setChangeType(event.target.value)}>
                <option value="reduce_quantity">Reduce agreed quantity</option>
                <option value="extend_delivery_window">Extend pickup window</option>
                {order.status === "partially_allocated" && <option value="cancel_remaining">Keep allocated quantity only</option>}
              </select>
            </label>
            {changeType === "reduce_quantity" && <label>New total ({order.unit_code})
              <Input type="number" name="quantity" min="0.001" step="0.001" required />
            </label>}
            {changeType === "extend_delivery_window" && <label>New end date<Input type="date" name="date" required /></label>}
            <label>Reason<Input name="reason" required minLength={3} maxLength={500} /></label>
            <div className="flex gap-2">
              <Button type="submit" disabled={busy}>Send request</Button>
              <Button type="button" variant="ghost" disabled={busy} onClick={() => setEditing(false)}>Cancel</Button>
            </div>
          </form>
        ) : <Button variant="secondary" className="w-fit" disabled={busy} onClick={() => { setEditing(true); setCancelling(false); }}>Request a change</Button>
      )}
      {beforeDispatch && (
        cancelling ? (
          <form className="grid max-w-lg gap-2 rounded-lg border border-border-subtle p-3" onSubmit={(event) => {
            event.preventDefault();
            const trimmed = cancelReason.trim();
            if (!trimmed) {
              setCancelError("Provide a reason for cancelling the order.");
              return;
            }
            void submit(`/orders/${order.id}/status`, { status: "cancelled", reason: trimmed }, setCancelError);
          }}>
            <p className="text-charcoal-700">Cancelling this order releases any reserved produce so it becomes available again.</p>
            <label>Cancellation reason
              <Input name="cancel_reason" required maxLength={500} value={cancelReason}
                onChange={(event) => { setCancelReason(event.target.value); setCancelError(null); }}
                placeholder="Explain why you are cancelling this order" />
            </label>
            {cancelError && <p role="alert" className="text-danger-700">{cancelError}</p>}
            <div className="flex flex-wrap gap-2">
              <Button type="submit" variant="danger" disabled={busy}>Confirm cancellation</Button>
              <Button type="button" variant="ghost" disabled={busy} onClick={() => { setCancelling(false); setCancelError(null); }}>Keep order</Button>
            </div>
          </form>
        ) : <Button variant="ghost" className="w-fit text-danger-700" disabled={busy} onClick={() => { setCancelling(true); setEditing(false); }}>Cancel order</Button>
      )}
    </div>
  );
}

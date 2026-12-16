import { randomUUID } from "node:crypto";
import { expect, test, type APIResponse, type Page } from "@playwright/test";

const origin = "http://localhost:3000";
const password = "Mango-Harvest-2027";

async function data<T>(response: APIResponse): Promise<T> {
  expect(response.ok(), `${response.url()}: ${await response.text()}`).toBeTruthy();
  return response.json() as Promise<T>;
}

async function write<T>(page: Page, path: string, body: object | Buffer, method = "POST") {
  const cookies = await page.context().cookies(origin);
  return data<T>(await page.request.fetch(`${origin}/api/v1${path}`, {
    method,
    data: body,
    headers: {
      Origin: origin,
      "X-CSRF-Token": cookies.find((cookie) => cookie.name === "kt_csrf")?.value ?? "",
      ...(Buffer.isBuffer(body) ? { "Content-Type": "application/pdf" } : {}),
    },
  }));
}

type Ref = { id: number; name: string; code: string };

test("farmer and buyer agree, revise a short harvest and record a short receipt", { tag: "@pickup" }, async ({ page: farmer, browser }) => {
  const buyer = await browser.newPage({ baseURL: origin, viewport: farmer.viewportSize() ?? undefined });
  const admin = await browser.newPage({ baseURL: origin });
  const tag = randomUUID().slice(0, 8);
  const growerName = `Pickup Grower ${tag}`;

  try {
    await write(farmer, "/auth/register/farmer", {
      full_name: growerName,
      phone: `9${Math.floor(100000000 + Math.random() * 900000000)}`,
      password,
    });
    await write(buyer, "/auth/register/buyer", {
      full_name: "Pickup Buyer", email: `pickup-${tag}@example.com`,
      password, business_name: "Pickup Produce", business_type: "retailer",
    });
    const pdf = Buffer.from("%PDF-1.4 pickup test document");
    const upload = await write<{ media_id: string }>(buyer, "/media/upload-url", {
      purpose: "verification_doc", content_type: "application/pdf", size_bytes: pdf.length,
    });
    await write(buyer, `/media/${upload.media_id}/upload`, pdf, "PUT");
    await write(buyer, `/media/${upload.media_id}/complete`, {});
    const verification = await write<{ id: string }>(buyer, "/buyer/verification", {
      documents: [{ media_asset_id: upload.media_id, doc_type: "other" }],
    });
    await write(admin, "/auth/login", {
      identifier: "e2e-admin@krishitech.local", password: "Konkan-Server-2027",
    });
    await write(admin, `/admin/verification-requests/${verification.id}/decide`, { decision: "approved" });

    async function refs(path: string) {
      return data<Ref[]>(await farmer.request.get(`${origin}/api/v1/ref/${path}`));
    }
    const [states, crops, units] = await Promise.all([refs("states"), refs("crops"), refs("units")]);
    const goa = states.find((state) => state.code === "GA")!;
    const tomato = crops.find((crop) => crop.name === "Tomato")!;
    const kg = units.find((unit) => unit.code === "KG")!;
    const acre = units.find((unit) => unit.code === "ACRE")!;
    const [district] = await refs(`districts?state=${goa.id}`);
    const farm = await write<{ id: string }>(farmer, "/farms", {
      name: `Pickup farm ${tag}`, state_id: goa.id, district_id: district.id,
    });
    const plot = await write<{ id: string }>(farmer, `/farms/${farm.id}/plots`, {
      name: "Pickup plot", area: "2", area_unit_id: acre.id,
    });
    const day = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
    const cycle = await write<{ id: string }>(farmer, "/crop-cycles", {
      plot_id: plot.id, crop_id: tomato.id, sowing_date: day(-30), cultivated_area: "1", area_unit_id: acre.id,
    });
    await write(farmer, `/crop-cycles/${cycle.id}/availability`, {
      expected_from: day(0), expected_to: day(3), quantity_estimate: "300", quantity_unit_id: kg.id,
      publish: true, show_farmer_name: true,
    });

    await buyer.goto("/buyer/discover");
    const listing = buyer.locator("section").filter({ hasText: `Farmer: ${growerName}` });
    await listing.getByRole("button", { name: "Make offer", exact: true }).click();
    const offer = buyer.locator("form").filter({ has: buyer.getByRole("button", { name: "Send offer" }) });
    await offer.getByRole("spinbutton").nth(0).fill("250");
    await offer.getByRole("spinbutton").nth(1).fill("28");
    await offer.getByLabel("Pickup terms").fill("Buyer collects at the farm gate");
    await offer.getByRole("button", { name: "Send offer" }).click();
    await expect(buyer.getByText("Offer sent to farmer.")).toBeVisible();

    await farmer.goto("/farmer/offers");
    await expect(farmer.getByText("Buyer collects at the farm gate")).toBeVisible();
    await farmer.getByRole("button", { name: "Accept and create order" }).click();
    await farmer.getByRole("link", { name: "View order", exact: true }).click();
    await expect(farmer.getByRole("link", { name: "Record a harvest" })).toHaveAttribute("href", `/farmer/crops/${cycle.id}`);
    await write(farmer, `/crop-cycles/${cycle.id}/harvest-events`, {
      harvest_date: day(0), lots: [{ quantity: "230", unit_id: kg.id, grade: "A" }],
    });
    await farmer.reload();
    await farmer.getByLabel("Quantity in KG").fill("230");
    await farmer.getByRole("button", { name: "Allocate lot" }).click();
    await expect(farmer.getByText("partially allocated", { exact: true })).toBeVisible();
    await expect(farmer.getByText(/Allocate the remaining 20 KG/)).toBeVisible();
    await farmer.getByRole("button", { name: "Request a change" }).click();
    await farmer.getByLabel("New total (KG)").fill("230");
    await farmer.getByLabel("Reason", { exact: true }).fill("Harvest was smaller than expected");
    await farmer.getByRole("button", { name: "Send request" }).click();
    await expect(farmer.getByText(/Your proposal/)).toBeVisible();
    await expect(farmer.getByText("Waiting for the buyer to respond to your proposed change.")).toBeVisible();

    await buyer.goto("/buyer/orders");
    await expect(buyer.getByText(/Accept or reject the farmer’s proposed change/)).toBeVisible();
    await buyer.getByRole("button", { name: "Accept change" }).click();
    await expect(buyer.getByText(/Removed from the agreement: 20/)).toBeVisible();
    await farmer.reload();
    await farmer.getByRole("button", { name: "Mark ready for pickup" }).click();
    await farmer.getByRole("button", { name: "Record handover" }).click();
    await expect(farmer.getByText("Handed over", { exact: true }).locator("..")).toContainText("230");

    await buyer.reload();
    await buyer.getByRole("button", { name: /Use full handover/ }).click();
    await expect(buyer.getByLabel("Accepted quantity (KG)")).toHaveValue(/230(?:\.0+)?/);
    await buyer.getByLabel("Accepted quantity (KG)").fill("225");
    await buyer.getByLabel("Reason for receiving less").fill("5 kg rejected during grading");
    await buyer.getByRole("button", { name: "Record receipt" }).click();
    await expect(buyer.getByText("Accepted by buyer", { exact: true }).locator("..")).toContainText("225");
    await buyer.getByRole("button", { name: "Complete order" }).click();
    await expect(buyer.getByText("completed", { exact: true })).toBeVisible();
    await farmer.reload();
    await expect(farmer.getByText("Receipt note: 5 kg rejected during grading")).toBeVisible();
  } finally {
    await Promise.all([buyer.close(), admin.close()]);
  }
});

test("buyer cancels before handover, releasing reserved produce and rejecting stale cancel after handover", { tag: "@pickup" }, async ({ page: farmer, browser }) => {
  const buyer = await browser.newPage({ baseURL: origin, viewport: farmer.viewportSize() ?? undefined });
  const admin = await browser.newPage({ baseURL: origin });
  const tag = randomUUID().slice(0, 8);

  try {
    await write(farmer, "/auth/register/farmer", {
      full_name: `Cancel Grower ${tag}`,
      phone: `9${Math.floor(100000000 + Math.random() * 900000000)}`,
      password,
    });
    const farmerMe = await data<{ id: string }>(await farmer.request.get(`${origin}/api/v1/auth/me`));
    await write(buyer, "/auth/register/buyer", {
      full_name: "Cancel Buyer",
      email: `cancel-${tag}@example.com`,
      password,
      business_name: "Cancel Produce",
      business_type: "retailer",
    });
    const pdf = Buffer.from("%PDF-1.4 cancel test document");
    const upload = await write<{ media_id: string }>(buyer, "/media/upload-url", {
      purpose: "verification_doc",
      content_type: "application/pdf",
      size_bytes: pdf.length,
    });
    await write(buyer, `/media/${upload.media_id}/upload`, pdf, "PUT");
    await write(buyer, `/media/${upload.media_id}/complete`, {});
    const verification = await write<{ id: string }>(buyer, "/buyer/verification", {
      documents: [{ media_asset_id: upload.media_id, doc_type: "other" }],
    });
    await write(admin, "/auth/login", {
      identifier: "e2e-admin@krishitech.local",
      password: "Konkan-Server-2027",
    });
    await write(admin, `/admin/verification-requests/${verification.id}/decide`, { decision: "approved" });

    async function refs(path: string) {
      return data<Ref[]>(await farmer.request.get(`${origin}/api/v1/ref/${path}`));
    }
    const [states, crops, units] = await Promise.all([refs("states"), refs("crops"), refs("units")]);
    const goa = states.find((state) => state.code === "GA")!;
    const tomato = crops.find((crop) => crop.name === "Tomato")!;
    const kg = units.find((unit) => unit.code === "KG")!;
    const acre = units.find((unit) => unit.code === "ACRE")!;
    const [district] = await refs(`districts?state=${goa.id}`);
    const farm = await write<{ id: string }>(farmer, "/farms", {
      name: `Cancel farm ${tag}`,
      state_id: goa.id,
      district_id: district.id,
    });
    const plot = await write<{ id: string }>(farmer, `/farms/${farm.id}/plots`, {
      name: "Cancel plot",
      area: "2",
      area_unit_id: acre.id,
    });
    const day = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
    const cycle = await write<{ id: string }>(farmer, "/crop-cycles", {
      plot_id: plot.id,
      crop_id: tomato.id,
      sowing_date: day(-30),
      cultivated_area: "1",
      area_unit_id: acre.id,
    });
    const harvest = await write<{ lots: { id: string }[] }>(farmer, `/crop-cycles/${cycle.id}/harvest-events`, {
      harvest_date: day(0),
      lots: [{ quantity: "100", unit_id: kg.id, grade: "A" }],
    });
    const lotId = harvest.lots[0].id;

    async function createOrder(qty: string) {
      const offer = await write<{ id: string }>(buyer, "/offers", {
        farmer_id: farmerMe.id,
        crop_id: tomato.id,
        crop_cycle_id: cycle.id,
        quantity: qty,
        unit_id: kg.id,
        price_per_unit: "25",
        price_unit_id: kg.id,
        delivery_from: day(0),
        delivery_to: day(5),
        delivery_terms: "Buyer collects at farm gate",
      });
      return write<{ id: string }>(farmer, `/offers/${offer.id}/accept`, {});
    }

    const order1 = await createOrder("60");
    const order2 = await createOrder("80");
    await write(farmer, `/orders/${order1.id}/allocations`, { lot_id: lotId, quantity: "60" });

    await buyer.goto("/buyer/orders");
    const card1 = buyer.locator(`[id="${order1.id}"]`);
    await card1.getByRole("button", { name: "Cancel order" }).click();
    await expect(card1.getByText(/releases any reserved produce/i)).toBeVisible();
    await card1.getByLabel("Cancellation reason").fill("   ");
    await card1.getByRole("button", { name: "Confirm cancellation" }).click();
    await expect(card1.getByRole("alert")).toContainText("Provide a reason for cancelling the order.");

    await card1.getByLabel("Cancellation reason").fill("Transport unavailable");
    await card1.getByRole("button", { name: "Confirm cancellation" }).click();
    await expect(card1.getByText("cancelled", { exact: true })).toBeVisible();
    await expect(card1.getByText("Cancelled: Transport unavailable")).toBeVisible();

    await farmer.goto("/farmer/orders");
    const farmerCard1 = farmer.locator(`[id="${order1.id}"]`);
    await expect(farmerCard1.getByText("cancelled", { exact: true })).toBeVisible();
    await expect(farmerCard1.getByText("Cancelled: Transport unavailable")).toBeVisible();

    // Released 60 kg is now available to allocate 80 kg to order 2
    const farmerCard2 = farmer.locator(`[id="${order2.id}"]`);
    await farmerCard2.getByLabel(`Quantity in ${kg.code}`).fill("80");
    await farmerCard2.getByRole("button", { name: "Allocate lot" }).click();
    await expect(farmerCard2.getByText("allocated", { exact: true })).toBeVisible();

    // Stale cancel after handover shows a clear error
    await buyer.reload();
    const card2 = buyer.locator(`[id="${order2.id}"]`);
    await card2.getByRole("button", { name: "Cancel order" }).click();
    await write(farmer, `/orders/${order2.id}/status`, { status: "ready_for_pickup" });
    await write(farmer, `/orders/${order2.id}/status`, { status: "in_transit" });
    await card2.getByLabel("Cancellation reason").fill("Too late to cancel");
    await card2.getByRole("button", { name: "Confirm cancellation" }).click();
    await expect(card2.getByRole("alert")).toContainText("already been handed over");
  } finally {
    await Promise.all([buyer.close(), admin.close()]);
  }
});

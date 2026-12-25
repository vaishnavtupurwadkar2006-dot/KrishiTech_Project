"use client";

import {
  BarChart3,
  Bot,
  Building2,
  ClipboardList,
  FileSearch,
  Handshake,
  Home,
  IndianRupee,
  LogOut,
  Map,
  Menu,
  Package,
  ScrollText,
  ShieldCheck,
  Sprout,
  Truck,
  User,
  Users,
  Wheat,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ComponentType, type ReactNode } from "react";

import { Brand } from "@/components/layout/brand";
import { PageTransition } from "@/components/layout/page-transition";
import { CardSkeleton } from "@/components/ui/skeleton";
import { homeFor, type Role } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";

type NavItem = { href: string; label: string; icon: ComponentType<{ className?: string }>; ready?: boolean };

// `ready` marks pages that exist in Phase 2. Others are listed (so the shell is complete) but disabled
// with a "coming soon" hint instead of linking to empty pages.
export const NAV: Record<Role, NavItem[]> = {
  farmer: [
    { href: "/farmer", label: "Dashboard", icon: Home, ready: true },
    { href: "/farmer/farms", label: "My farms", icon: Map, ready: true },
    { href: "/farmer/crops", label: "Crop cycles", icon: Sprout, ready: true },
    { href: "/farmer/tasks", label: "Tasks", icon: ClipboardList, ready: true },
    { href: "/farmer/prices", label: "Mandi prices", icon: IndianRupee, ready: true },
    { href: "/farmer/opportunities", label: "Buyer opportunities", icon: FileSearch, ready: true },
    { href: "/farmer/offers", label: "Offers", icon: Handshake, ready: true },
    { href: "/farmer/harvest", label: "Harvest & lots", icon: Package, ready: true },
    { href: "/farmer/orders", label: "Orders", icon: Truck, ready: true },
    { href: "/farmer/assistant", label: "Assistant", icon: Bot, ready: true },
    { href: "/farmer/profile", label: "Profile", icon: User, ready: true },
  ],
  buyer: [
    { href: "/buyer", label: "Dashboard", icon: Home, ready: true },
    { href: "/buyer/discover", label: "Discover crops", icon: Sprout, ready: true },
    { href: "/buyer/requirements", label: "Requirements", icon: ClipboardList, ready: true },
    { href: "/buyer/offers", label: "Enquiries & offers", icon: Handshake, ready: true },
    { href: "/buyer/orders", label: "Orders", icon: Truck, ready: true },
    { href: "/buyer/prices", label: "Price benchmarks", icon: BarChart3, ready: true },
    { href: "/buyer/assistant", label: "Assistant", icon: Bot, ready: true },
    { href: "/buyer/profile", label: "Business profile", icon: Building2, ready: true },
  ],
  admin: [
    { href: "/admin", label: "Dashboard", icon: Home, ready: true },
    { href: "/admin/users", label: "Users", icon: Users, ready: true },
    { href: "/admin/verification", label: "Buyer verification", icon: ShieldCheck, ready: true },
    { href: "/admin/catalogue", label: "Crops & lifecycle", icon: Wheat, ready: true },
    { href: "/admin/market-data", label: "Imports & sync", icon: BarChart3, ready: true },
    { href: "/admin/audit", label: "Audit log", icon: ScrollText, ready: true },
  ],
};

// Farmer bottom navigation on phones: the 4 most used destinations + "More".
const FARMER_BOTTOM = ["/farmer", "/farmer/crops", "/farmer/prices", "/farmer/offers"];

function isActive(pathname: string, href: string, role: Role) {
  return href === `/${role}` ? pathname === href : pathname.startsWith(href);
}

function NavLinks({ role, onNavigate }: { role: Role; onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <ul className="flex flex-col gap-1">
      {NAV[role].map(({ href, label, icon: Icon, ready }) => {
        const active = isActive(pathname, href, role);
        const base = "flex items-center gap-3 rounded-[10px] px-3 py-2.5 text-[15px]";
        return (
          <li key={href}>
            {ready ? (
              <Link
                href={href}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                className={cn(
                  base,
                  active ? "bg-forest-700 font-semibold text-white" : "text-[#cfe3d6] hover:bg-white/8 hover:text-white",
                )}
              >
                <Icon className="size-[18px] shrink-0" />
                {label}
              </Link>
            ) : (
              <span
                aria-disabled="true"
                title="Coming in a later phase"
                className={cn(base, "cursor-not-allowed text-[#cfe3d6]/45")}
              >
                <Icon className="size-[18px] shrink-0" />
                {label}
                <span className="ml-auto text-[10px] uppercase tracking-wide text-[#cfe3d6]/45">soon</span>
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Sidebar({ role, subtitle, onSignOut }: { role: Role; subtitle?: ReactNode; onSignOut: () => void }) {
  return (
    <aside className="hidden w-64 shrink-0 flex-col gap-4 bg-forest-950 px-4 py-6 text-white lg:flex">
      <div className="flex flex-col gap-1 px-2">
        <Link href={homeFor(role)} aria-label="KrishiTech home">
          <Brand light />
        </Link>
        {subtitle && <div className="text-[13px] text-[#9fbfae]">{subtitle}</div>}
      </div>
      <nav aria-label={`${role} navigation`} className="flex-1">
        <NavLinks role={role} />
      </nav>
      <button
        type="button"
        onClick={onSignOut}
        className="flex items-center gap-3 rounded-[10px] px-3 py-2.5 text-[15px] text-[#cfe3d6] hover:bg-white/8 hover:text-white"
      >
        <LogOut className="size-[18px]" /> Sign out
      </button>
    </aside>
  );
}

function MobileTopBar({ role, onMenu }: { role: Role; onMenu: () => void }) {
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-line bg-surface/95 px-4 backdrop-blur lg:hidden">
      <Link href={homeFor(role)} aria-label="KrishiTech home">
        <Brand compact />
      </Link>
      <button type="button" onClick={onMenu} className="rounded-full p-3 hover:bg-soft-100" aria-label="Open menu">
        <Menu className="size-5" />
      </button>
    </header>
  );
}

function MobileBottomNav({ onMore }: { onMore: () => void }) {
  const pathname = usePathname();
  const items = NAV.farmer.filter((i) => FARMER_BOTTOM.includes(i.href));
  return (
    <nav
      aria-label="Farmer quick navigation"
      className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      {items.map(({ href, label, icon: Icon, ready }) => {
        const active = isActive(pathname, href, "farmer");
        const cls = cn(
          "flex min-h-16 flex-col items-center justify-center gap-1 text-[11px] font-medium",
          active ? "text-forest-700" : ready ? "text-charcoal-600" : "text-charcoal-600/45",
        );
        return ready ? (
          <Link key={href} href={href} className={cls} aria-current={active ? "page" : undefined}>
            <Icon className="size-5" />
            {label.split(" ")[0]}
          </Link>
        ) : (
          <span key={href} className={cls} aria-disabled="true" title="Coming in a later phase">
            <Icon className="size-5" />
            {label.split(" ")[0]}
          </span>
        );
      })}
      <button type="button" onClick={onMore} className="flex min-h-16 flex-col items-center justify-center gap-1 text-[11px] font-medium text-charcoal-600">
        <Menu className="size-5" />
        More
      </button>
    </nav>
  );
}

function MobileDrawer({ role, open, onClose, onSignOut }: { role: Role; open: boolean; onClose: () => void; onSignOut: () => void }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
      <button type="button" className="absolute inset-0 bg-forest-950/40" aria-label="Close menu" onClick={onClose} />
      <div className="absolute inset-y-0 left-0 flex w-[min(320px,85vw)] flex-col gap-4 overflow-y-auto bg-forest-950 px-4 py-5 text-white">
        <div className="flex items-center justify-between px-2">
          <Brand light />
          <button type="button" onClick={onClose} className="rounded-full p-2 hover:bg-white/10" aria-label="Close menu">
            <X className="size-5" />
          </button>
        </div>
        <NavLinks role={role} onNavigate={onClose} />
        <button type="button" onClick={onSignOut} className="mt-auto flex items-center gap-3 rounded-[10px] px-3 py-3 text-[#cfe3d6] hover:bg-white/8">
          <LogOut className="size-[18px]" /> Sign out
        </button>
      </div>
    </div>
  );
}

/** Role-specific shell with its own guard: signed-out users go to /login, other roles go home. */
export function RoleShell({ role, children }: { role: Role; children: ReactNode }) {
  const { me, loading, signOut } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [drawer, setDrawer] = useState(false);

  useEffect(() => {
    if (loading) return;
    if (!me) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    else if (me.role !== role) router.replace(homeFor(me.role));
  }, [loading, me, role, router, pathname]);

  if (loading || !me || me.role !== role) {
    return (
      <div className="mx-auto flex max-w-5xl flex-col gap-4 p-6" aria-busy="true">
        <CardSkeleton lines={2} />
        <CardSkeleton />
      </div>
    );
  }

  const subtitle =
    role === "buyer" && me.buyer ? (
      <>
        {me.buyer.business_name} ·{" "}
        <span className={me.buyer.verification_status === "verified" ? "text-[#bfe3b2]" : "text-[#f6c88f]"}>
          {me.buyer.verification_status === "verified" ? "Verified" : "Not verified yet"}
        </span>
      </>
    ) : role === "admin" ? (
      <span className="text-gold-500">Admin</span>
    ) : undefined;

  return (
    <div className="flex min-h-dvh">
      <Sidebar role={role} subtitle={subtitle} onSignOut={signOut} />
      <div className="flex min-w-0 flex-1 flex-col">
        <MobileTopBar role={role} onMenu={() => setDrawer(true)} />
        <main id="main" className={cn("mx-auto w-full max-w-[1280px] flex-1 px-4 py-6 sm:px-8 lg:py-8", role === "farmer" && "pb-28 lg:pb-8")}>
          <PageTransition>{children}</PageTransition>
        </main>
      </div>
      {role === "farmer" && <MobileBottomNav onMore={() => setDrawer(true)} />}
      <MobileDrawer role={role} open={drawer} onClose={() => setDrawer(false)} onSignOut={signOut} />
    </div>
  );
}

import Image from "next/image";

import icon from "@/assets/brand/krishitech-icon.svg";
import logoOnDark from "@/assets/brand/krishitech-logo-on-dark.svg";
import logoOnLight from "@/assets/brand/krishitech-logo-on-light.svg";
import { cn } from "@/lib/utils";

const RATIO = 852 / 244; // viewBox of the full logo files

/** Square emblem-only icon: the same artwork as the favicon, for places too narrow for the full logo. */
export function BrandMark({ size = 36, className }: { size?: number; className?: string }) {
  return <Image src={icon} alt="KrishiTech" width={size} height={size} unoptimized priority className={cn("shrink-0", className)} />;
}

/**
 * Full KrishiTech logo (emblem + wordmark).
 * - `light`: for dark backgrounds (white "Krishi", gold "Tech"); the default has darker tones for light backgrounds.
 * - `compact`: shows only the square icon on screens narrower than 360px.
 */
export function Brand({ light = false, compact = false, height = 36 }: { light?: boolean; compact?: boolean; height?: number }) {
  return (
    <span className="flex items-center">
      {compact && <BrandMark size={height} className="min-[360px]:hidden" />}
      <Image
        src={light ? logoOnDark : logoOnLight}
        alt="KrishiTech"
        width={Math.round(height * RATIO)}
        height={height}
        unoptimized
        priority
        className={cn("shrink-0", compact && "max-[359.98px]:hidden")}
      />
    </span>
  );
}

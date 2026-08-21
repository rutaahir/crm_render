"use client";

import Image from "next/image";
import { usePathname } from "next/navigation";
import { useEffect } from "react";

export function HomeFixedEarthBackground() {
  const pathname = usePathname();
  const isHome = pathname === "/";

  useEffect(() => {
    if (!isHome) return;
    document.documentElement.classList.add("home-earth-fixed");
    return () => document.documentElement.classList.remove("home-earth-fixed");
  }, [isHome]);

  if (!isHome) return null;

  return (
    <div
      aria-hidden
      className="pointer-events-none fixed inset-0 z-0 h-[100dvh] w-full overflow-hidden"
    >
      <Image
        src="/hero/globe-landmarks.png"
        alt=""
        fill
        priority
        sizes="100vw"
        className="scale-[1.04] object-cover object-[center_top]"
      />
      {/* Even wash only — no diagonal shine/light beam on the homepage. */}
      <div className="absolute inset-0 bg-white/50" />
    </div>
  );
}

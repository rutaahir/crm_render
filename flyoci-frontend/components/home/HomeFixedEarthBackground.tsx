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
        className="scale-[1.02] object-cover object-[center_top] blur-[0.9px]"
      />
      <div className="absolute inset-0 bg-gradient-to-b from-white/82 via-white/35 to-white/55" />
    </div>
  );
}

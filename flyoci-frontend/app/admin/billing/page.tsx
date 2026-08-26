"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function BillingRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace("/admin/revenue?tab=pending");
  }, [router]);

  return (
    <div className="rounded-[12px] border border-[#D9E1EA] bg-white p-6 text-sm text-[#627D98]">
      Billing now lives in Revenue. Opening outstanding payments…
    </div>
  );
}

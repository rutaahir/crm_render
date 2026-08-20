/** Shared homepage visual language — matches globals.css / tailwind brand tokens. */
export const home = {
  section: "relative overflow-hidden py-12 sm:py-14 lg:py-16",
  sectionSoft: "relative overflow-hidden bg-[#f8fbff] py-12 sm:py-14 lg:py-16",
  sectionWhite: "relative overflow-hidden bg-white py-12 sm:py-14 lg:py-16",
  container: "relative mx-auto w-full max-w-[1320px] px-4 sm:px-6 lg:px-8",
  eyebrow:
    "inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-[#163a5c]",
  h2: "font-heading text-[clamp(1.75rem,3.2vw,2.4rem)] font-bold leading-tight tracking-[-0.02em] text-[#071422]",
  lead: "mt-3 inline-block max-w-2xl rounded-2xl bg-white/90 px-4 py-2.5 text-[15px] font-semibold leading-relaxed text-[#0d1f2d] shadow-sm backdrop-blur-md sm:text-base",
  card: "rounded-2xl border border-white/80 bg-white/95 shadow-[0_16px_44px_rgba(15,42,67,0.12)] backdrop-blur-md",
  chip: "rounded-full border border-white/80 bg-white/90 px-3.5 py-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-[#163a5c] shadow-sm backdrop-blur-md",
  linkAccent: "font-semibold text-[#163a5c] transition-colors hover:text-[#071422]",
  btnPrimary:
    "inline-flex items-center justify-center gap-2 rounded-xl bg-primary px-6 py-3.5 text-[15px] font-bold text-white shadow-btn transition hover:bg-accent hover:shadow-btn-hover",
  btnDark:
    "inline-flex w-full items-center justify-center gap-2 rounded-xl bg-dark px-4 py-3 text-[14px] font-bold text-white transition hover:bg-primary",
  btnOutline:
    "inline-flex items-center justify-center gap-2 rounded-xl border border-white/80 bg-white/90 px-5 py-3 text-sm font-semibold text-[#071422] shadow-sm backdrop-blur-md transition hover:border-primary/40 hover:bg-white",
} as const;

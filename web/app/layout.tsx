import type { Metadata, Viewport } from "next";
import { type ReactNode, Suspense } from "react";
import "@fontsource-variable/source-sans-3/wght.css";
import "./globals.css";
import { Loading } from "@/components/bits";
import { Shell } from "@/components/shell";

export const metadata: Metadata = { title: "Sensor Check", description: "Find the readings you cannot trust, and the alarms that matter." };
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: [{ media: "(prefers-color-scheme: light)", color: "#ffffff" }, { media: "(prefers-color-scheme: dark)", color: "#0b171c" }] };

// before the first paint, so a dark control room never sees a white flash
const theme = `try{var t=localStorage.getItem("shift");document.documentElement.dataset.shift=t||(matchMedia("(prefers-color-scheme: dark)").matches?"night":"day")}catch(e){document.documentElement.dataset.shift="day"}`;

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: theme }} /></head>
      <body><Suspense fallback={<Loading />}><Shell>{children}</Shell></Suspense></body>
    </html>
  );
}

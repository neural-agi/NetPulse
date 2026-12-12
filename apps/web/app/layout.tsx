import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "NetPulse", description: "Understand your internet reliability." };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}

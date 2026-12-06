import type { Metadata } from "next";
import type { ReactNode } from "react";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Tradex", template: "%s · Tradex" },
  description: "AI research & trading dashboard",
  robots: { index: false, follow: false },
};

// Root HTML frame only. Excluded from coverage: it renders <html>/<body>, which jsdom can't mount;
// all visible layout lives in components/layout (tested).
export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en" className="dark font-sans">
      <body className="antialiased">{children}</body>
    </html>
  );
}

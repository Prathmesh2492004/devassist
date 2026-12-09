import type { Metadata } from "next";
import { IBM_Plex_Sans, JetBrains_Mono } from "next/font/google";
import Link from "next/link";
import { SessionProvider, UserMenu } from "@/components/session";
import "./globals.css";

const plexSans = IBM_Plex_Sans({
  variable: "--font-plex-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "DevAssist",
  description:
    "Ask questions about your codebase and get automatic pull request reviews.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      {/* Browser extensions (ColorZilla, Grammarly and others) add attributes to <body> before
          React loads, which React would report as a mismatch. This ignores attribute
          differences on <body> itself only; everything inside is still checked. */}
      <body
        className={`${plexSans.variable} ${jetbrainsMono.variable} font-sans antialiased`}
        suppressHydrationWarning
      >
        <SessionProvider>
          <header className="border-b border-line">
            <nav className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-4 py-4">
              <Link href="/" className="text-lg font-bold tracking-tight">
                Dev<span className="text-accent">Assist</span>
              </Link>
              <div className="flex items-center gap-5">
                <Link
                  href="/dashboard"
                  className="text-sm text-muted hover:text-accent"
                >
                  Dashboard
                </Link>
                <Link
                  href="/metrics"
                  className="text-sm text-muted hover:text-accent"
                >
                  Metrics
                </Link>
                <UserMenu />
              </div>
            </nav>
          </header>
          <main>{children}</main>
        </SessionProvider>
      </body>
    </html>
  );
}

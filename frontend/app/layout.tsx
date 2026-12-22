import type { Metadata } from "next";
import type { ReactNode } from "react";
import { GeistSans } from "geist/font/sans";
import { AuthProvider } from "../components/auth";
import { ToastProvider } from "../components/toasts";

import "./globals.css";

export const metadata: Metadata = {
  title: "Twiggy Genie",
  description: "Discover restaurants and order food with Genie.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className={GeistSans.variable}>
        <ToastProvider>
          <AuthProvider>{children}</AuthProvider>
        </ToastProvider>
      </body>
    </html>
  );
}

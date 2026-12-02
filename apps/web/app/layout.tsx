import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "./styles/layout.css";
import "./styles/workflow.css";
import "./styles/preview.css";
import "./styles/library.css";
import "./styles/responsive.css";
import "./audio/audio.css";
import "./audio/audio-responsive.css";
import "./approvals/approval.css";

export const metadata: Metadata = {
  title: "AI Animation Studio | Production Workspace",
  description: "Manage production assets, audio, and approval gates for animation projects.",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

import type { ReactNode } from "react";
import "./globals.css";

export const metadata = {
  title: "無線電河道",
  description: "公開無線電通聯瀏覽（無線電河道）",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-Hant-TW">
      <body>{children}</body>
    </html>
  );
}

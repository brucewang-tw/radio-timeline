import type { ReactNode } from "react";
import "./globals.css";

export const metadata = {
  title: "無線電通聯時間軸",
  description: "公開無線電通聯瀏覽",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-Hant-TW">
      <body>{children}</body>
    </html>
  );
}

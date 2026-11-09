import type { ReactNode } from "react";
import AdminShell from "./AdminShell";
import "./admin.css";

export const metadata = { title: "管理後台｜無線電河道" };

export default function AdminLayout({ children }: { children: ReactNode }) {
  return <AdminShell>{children}</AdminShell>;
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { AdminApiError, fetchWhoami } from "../../lib/adminApi";

const LINKS = [
  { href: "/admin/channels", label: "頻道", testid: "nav-channels" },
  { href: "/admin/transcriptions", label: "轉錄", testid: "nav-transcriptions" },
  { href: "/admin/retention", label: "保留天數", testid: "nav-retention" },
  { href: "/admin/import-source", label: "錄音來源", testid: "nav-import-source" },
  { href: "/admin/imports", label: "匯入紀錄", testid: "nav-imports" },
  { href: "/admin/audit", label: "操作紀錄", testid: "nav-audit" },
  { href: "/admin/test-data", label: "測試資料", testid: "nav-test-data" },
  { href: "/admin/ops", label: "維運", testid: "nav-ops" },
];

export default function AdminShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const [actor, setActor] = useState<string | null>(null);
  const [gate, setGate] = useState<"loading" | "401" | "403" | "ok" | "error">("loading");
  const [message, setMessage] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchWhoami()
      .then((body) => {
        if (cancelled) return;
        setActor(body.actor);
        setGate("ok");
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof AdminApiError && err.status === 401) {
          setMessage(err.message || "未驗證");
          setGate("401");
          return;
        }
        if (err instanceof AdminApiError && err.status === 403) {
          setMessage(err.message || "拒絕存取");
          setGate("403");
          return;
        }
        setMessage(err instanceof Error ? err.message : "無法載入管理頁");
        setGate("error");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (gate === "401") {
    return (
      <div className="admin-gate" data-testid="admin-unauth">
        {message}
      </div>
    );
  }
  if (gate === "403") {
    return (
      <div className="admin-gate" data-testid="admin-forbidden">
        {message}
      </div>
    );
  }
  if (gate !== "ok") {
    return (
      <div className="admin-gate" data-testid="admin-loading">
        {gate === "error" ? message : "載入中…"}
      </div>
    );
  }

  return (
    <div className="admin-shell" data-testid="admin-shell">
      <nav className="admin-nav" data-testid="admin-nav">
        <h1>管理後台</h1>
        <p className="actor" data-testid="admin-actor">
          管理者：{actor}
        </p>
        {LINKS.map((link) => (
          <Link
            key={link.href}
            href={link.href}
            data-testid={link.testid}
            aria-current={path === link.href ? "page" : undefined}
          >
            {link.label}
          </Link>
        ))}
      </nav>
      <div className="admin-main" data-testid="admin-main">
        {children}
      </div>
    </div>
  );
}

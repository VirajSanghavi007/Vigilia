import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { downloadCsv } from "../lib/csv";

type Notify = (message: string) => void;

const NoticeContext = createContext<Notify>(() => undefined);

export const NOTICE_MS = 4000;

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notice, setNotice] = useState<{ id: number; message: string } | null>(null);
  const notify = useCallback<Notify>((message) => setNotice({ id: Date.now(), message }), []);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(null), NOTICE_MS);
    return () => clearTimeout(timer);
  }, [notice]);

  return (
    <NoticeContext.Provider value={notify}>
      {children}
      <div className="notice-region" aria-label="Action notices" aria-live="polite">
        {notice && (
          <div className="notice" key={notice.id}>
            <span>{notice.message}</span>
            <button type="button" aria-label="Dismiss notice" onClick={() => setNotice(null)}><X size={12} /></button>
          </div>
        )}
      </div>
    </NoticeContext.Provider>
  );
}

export function useNotice(): Notify {
  return useContext(NoticeContext);
}

export function useExport(): (stem: string, rows: object[]) => void {
  const notify = useNotice();
  return useCallback((stem, rows) => {
    if (rows.length === 0) {
      notify("Nothing to export: no rows match the current filters");
      return;
    }
    const name = downloadCsv(stem, rows);
    notify(`Exported ${rows.length} ${rows.length === 1 ? "row" : "rows"} to ${name}`);
  }, [notify]);
}

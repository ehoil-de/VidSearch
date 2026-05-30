import { useCallback, useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";
import { ChevronRight, Folder, FileVideo, Loader2, ChevronLeft, LogOut } from "lucide-react";

const API_BASE = "/api";

interface Entry {
  type: "folder" | "file";
  name: string;
  path: string;
  size?: number;
}

interface BreadcrumbItem {
  name: string;
  path: string;
}

interface DropboxBrowserProps {
  open: boolean;
  accountName: string;
  onSelect: (path: string) => void;
  onClose: () => void;
  onDisconnect: () => void;
}

function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function DropboxBrowser({ open, accountName, onSelect, onClose, onDisconnect }: DropboxBrowserProps) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [loading, setLoading] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [breadcrumbs, setBreadcrumbs] = useState<BreadcrumbItem[]>([{ name: "Dropbox", path: "" }]);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);

  const loadFolder = useCallback(async (path: string) => {
    setLoading(true);
    setError(null);
    setSelectedPath(null);
    try {
      const res = await fetch(`${API_BASE}/dropbox/files?path=${encodeURIComponent(path)}`);
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "파일 목록을 불러오지 못했습니다.");
      }
      const data = await res.json();
      setEntries(data.entries ?? []);
    } catch (e) {
      setEntries([]);
      setError(e instanceof Error ? e.message : "파일 목록을 불러오지 못했습니다.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      setBreadcrumbs([{ name: "Dropbox", path: "" }]);
      loadFolder("");
    }
  }, [open, loadFolder]);

  const handleFolderClick = useCallback((entry: Entry) => {
    setBreadcrumbs(prev => [...prev, { name: entry.name, path: entry.path }]);
    loadFolder(entry.path);
  }, [loadFolder]);

  const handleBreadcrumbClick = useCallback((index: number) => {
    const next = breadcrumbs.slice(0, index + 1);
    setBreadcrumbs(next);
    loadFolder(next[next.length - 1].path);
  }, [breadcrumbs, loadFolder]);

  const handleBack = useCallback(() => {
    if (breadcrumbs.length <= 1) return;
    const next = breadcrumbs.slice(0, -1);
    setBreadcrumbs(next);
    loadFolder(next[next.length - 1].path);
  }, [breadcrumbs, loadFolder]);

  const handleConfirm = useCallback(() => {
    if (!selectedPath) return;
    onSelect(selectedPath);
  }, [selectedPath, onSelect]);

  const handleDisconnect = useCallback(async () => {
    if (disconnecting) return;
    setDisconnecting(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/auth/dropbox/disconnect`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "Dropbox 연결 해제에 실패했습니다.");
      }
      setEntries([]);
      setSelectedPath(null);
      onDisconnect();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Dropbox 연결 해제에 실패했습니다.");
    } finally {
      setDisconnecting(false);
    }
  }, [disconnecting, onClose, onDisconnect]);

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="sm:max-w-lg max-h-[80vh] flex flex-col">
        <DialogHeader>
          <DialogTitle className="text-base font-semibold">Dropbox 파일 선택</DialogTitle>
          <p className="text-xs text-muted-foreground">{accountName}</p>
        </DialogHeader>

        {/* Breadcrumb */}
        <div className="flex items-center gap-1 text-sm overflow-x-auto py-1 border-b border-border flex-shrink-0">
          {breadcrumbs.length > 1 && (
            <button onClick={handleBack} className="p-1 rounded hover:bg-muted transition-colors flex-shrink-0">
              <ChevronLeft className="w-4 h-4" />
            </button>
          )}
          {breadcrumbs.map((crumb, i) => (
            <span key={crumb.path} className="flex items-center gap-1 flex-shrink-0">
              {i > 0 && <ChevronRight className="w-3 h-3 text-muted-foreground" />}
              <button
                onClick={() => handleBreadcrumbClick(i)}
                className={`hover:text-foreground transition-colors whitespace-nowrap ${i === breadcrumbs.length - 1 ? "text-foreground font-medium" : "text-muted-foreground"}`}
              >
                {crumb.name}
              </button>
            </span>
          ))}
        </div>

        {/* File list */}
        <div className="flex-1 overflow-y-auto min-h-0">
          {loading ? (
            <div className="flex items-center justify-center h-32">
              <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
            </div>
          ) : error ? (
            <div className="flex flex-col items-center justify-center h-32 gap-3 text-center">
              <p className="text-sm text-red-500">{error}</p>
              <button
                onClick={() => loadFolder(breadcrumbs[breadcrumbs.length - 1].path)}
                className="px-3 py-1.5 text-sm rounded-md border border-border hover:bg-muted transition-colors"
              >
                다시 시도
              </button>
            </div>
          ) : entries.length === 0 ? (
            <div className="flex items-center justify-center h-32 text-sm text-muted-foreground">
              영상 파일이 없습니다
            </div>
          ) : (
            <div className="py-1">
              {entries.map((entry) => (
                <button
                  key={entry.path}
                  onClick={() => {
                    if (entry.type === "folder") handleFolderClick(entry);
                    else setSelectedPath(prev => prev === entry.path ? null : entry.path);
                  }}
                  className={`
                    w-full flex items-center gap-3 px-3 py-2 text-sm rounded-md transition-colors text-left
                    ${entry.type === "file" && selectedPath === entry.path
                      ? "bg-primary/10 text-primary"
                      : "hover:bg-muted"
                    }
                  `}
                >
                  {entry.type === "folder" ? (
                    <Folder className="w-4 h-4 text-blue-400 flex-shrink-0" />
                  ) : (
                    <FileVideo className="w-4 h-4 text-primary/70 flex-shrink-0" />
                  )}
                  <span className="flex-1 truncate">{entry.name}</span>
                  {entry.type === "folder" && <ChevronRight className="w-4 h-4 text-muted-foreground flex-shrink-0" />}
                  {entry.type === "file" && entry.size !== undefined && (
                    <span className="text-xs text-muted-foreground flex-shrink-0">{formatSize(entry.size)}</span>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between gap-2 pt-2 border-t border-border flex-shrink-0">
          <button
            onClick={handleDisconnect}
            disabled={disconnecting}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm text-muted-foreground hover:bg-muted hover:text-foreground transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            title="Dropbox 연결 해제"
          >
            <LogOut className="w-4 h-4" />
            연결 해제
          </button>
          <div className="flex justify-end gap-2">
            <button
              onClick={onClose}
              className="px-4 py-2 text-sm rounded-lg border border-border hover:bg-muted transition-colors"
            >
              취소
            </button>
            <button
              onClick={handleConfirm}
              disabled={!selectedPath}
              className="px-4 py-2 text-sm rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            >
              선택
            </button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

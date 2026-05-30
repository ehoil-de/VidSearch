import { useCallback, useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";
import { ChevronLeft, ChevronRight, FileVideo, Folder, Loader2, LogOut } from "lucide-react";

const API_BASE = "/api";

interface Entry {
  type: "folder" | "file";
  name: string;
  id: string;
  size?: number | null;
  can_download?: boolean;
}

interface BreadcrumbItem {
  name: string;
  id: string;
}

interface GoogleDriveBrowserProps {
  open: boolean;
  accountName: string;
  onSelect: (file: { id: string; name: string }) => void;
  onClose: () => void;
  onDisconnect: () => void;
}

function formatSize(bytes?: number | null): string {
  if (!bytes) return "";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function GoogleDriveBrowser({ open, accountName, onSelect, onClose, onDisconnect }: GoogleDriveBrowserProps) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [loading, setLoading] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [breadcrumbs, setBreadcrumbs] = useState<BreadcrumbItem[]>([{ name: "Drive", id: "root" }]);
  const [selectedFile, setSelectedFile] = useState<Entry | null>(null);

  const loadFolder = useCallback(async (folderId: string) => {
    setLoading(true);
    setError(null);
    setSelectedFile(null);
    try {
      const res = await fetch(`${API_BASE}/google-drive/files?folder_id=${encodeURIComponent(folderId)}`);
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
      setBreadcrumbs([{ name: "Drive", id: "root" }]);
      loadFolder("root");
    }
  }, [loadFolder, open]);

  const handleFolderClick = useCallback((entry: Entry) => {
    setBreadcrumbs(prev => [...prev, { name: entry.name, id: entry.id }]);
    loadFolder(entry.id);
  }, [loadFolder]);

  const handleBreadcrumbClick = useCallback((index: number) => {
    const next = breadcrumbs.slice(0, index + 1);
    setBreadcrumbs(next);
    loadFolder(next[next.length - 1].id);
  }, [breadcrumbs, loadFolder]);

  const handleBack = useCallback(() => {
    if (breadcrumbs.length <= 1) return;
    const next = breadcrumbs.slice(0, -1);
    setBreadcrumbs(next);
    loadFolder(next[next.length - 1].id);
  }, [breadcrumbs, loadFolder]);

  const handleConfirm = useCallback(() => {
    if (!selectedFile) return;
    onSelect({ id: selectedFile.id, name: selectedFile.name });
  }, [onSelect, selectedFile]);

  const handleDisconnect = useCallback(async () => {
    if (disconnecting) return;
    setDisconnecting(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/auth/google-drive/disconnect`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "Google Drive 연결 해제에 실패했습니다.");
      }
      setEntries([]);
      setSelectedFile(null);
      onDisconnect();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Google Drive 연결 해제에 실패했습니다.");
    } finally {
      setDisconnecting(false);
    }
  }, [disconnecting, onClose, onDisconnect]);

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="sm:max-w-lg max-h-[80vh] flex flex-col">
        <DialogHeader>
          <DialogTitle className="text-base font-semibold">Google Drive 파일 선택</DialogTitle>
          <p className="text-xs text-muted-foreground">{accountName}</p>
        </DialogHeader>

        <div className="flex items-center gap-1 text-sm overflow-x-auto py-1 border-b border-border flex-shrink-0">
          {breadcrumbs.length > 1 && (
            <button onClick={handleBack} className="p-1 rounded hover:bg-muted transition-colors flex-shrink-0">
              <ChevronLeft className="w-4 h-4" />
            </button>
          )}
          {breadcrumbs.map((crumb, i) => (
            <span key={crumb.id} className="flex items-center gap-1 flex-shrink-0">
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

        <div className="flex-1 overflow-y-auto min-h-0">
          {loading ? (
            <div className="flex items-center justify-center h-32">
              <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
            </div>
          ) : error ? (
            <div className="flex flex-col items-center justify-center h-32 gap-3 text-center">
              <p className="text-sm text-red-500">{error}</p>
              <button
                onClick={() => loadFolder(breadcrumbs[breadcrumbs.length - 1].id)}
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
              {entries.map((entry) => {
                const disabled = entry.type === "file" && entry.can_download === false;
                return (
                  <button
                    key={entry.id}
                    onClick={() => {
                      if (entry.type === "folder") handleFolderClick(entry);
                      else if (!disabled) setSelectedFile(prev => prev?.id === entry.id ? null : entry);
                    }}
                    disabled={disabled}
                    className={`
                      w-full flex items-center gap-3 px-3 py-2 text-sm rounded-md transition-colors text-left
                      ${entry.type === "file" && selectedFile?.id === entry.id
                        ? "bg-primary/10 text-primary"
                        : "hover:bg-muted"
                      }
                      ${disabled ? "opacity-45 cursor-not-allowed" : ""}
                    `}
                    title={disabled ? "다운로드 권한이 없는 파일입니다." : entry.name}
                  >
                    {entry.type === "folder" ? (
                      <Folder className="w-4 h-4 text-blue-400 flex-shrink-0" />
                    ) : (
                      <FileVideo className="w-4 h-4 text-primary/70 flex-shrink-0" />
                    )}
                    <span className="flex-1 truncate">{entry.name}</span>
                    {entry.type === "folder" && <ChevronRight className="w-4 h-4 text-muted-foreground flex-shrink-0" />}
                    {entry.type === "file" && (
                      <span className="text-xs text-muted-foreground flex-shrink-0">{formatSize(entry.size)}</span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between gap-2 pt-2 border-t border-border flex-shrink-0">
          <button
            onClick={handleDisconnect}
            disabled={disconnecting}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm text-muted-foreground hover:bg-muted hover:text-foreground transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            title="Google Drive 연결 해제"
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
              disabled={!selectedFile}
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

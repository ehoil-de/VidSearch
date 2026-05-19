import { Upload } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { UploadModal, type UploadOptions } from "./UploadModal";
import { DropboxBrowser } from "./DropboxBrowser";

const API_BASE = "/api";

interface DropboxStatus {
  connected: boolean;
  configured?: boolean;
  account_name?: string;
}

interface VideoUploadProps {
  onVideoUpload: (file: File, options: UploadOptions) => void;
  onDropboxAnalyze: (dropboxPath: string, options: UploadOptions) => void;
  dropboxStatus: DropboxStatus | null;
  disabled?: boolean;
}

export function VideoUpload({ onVideoUpload, onDropboxAnalyze, dropboxStatus, disabled }: VideoUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [pendingDropboxPath, setPendingDropboxPath] = useState<string | null>(null);
  const [isBrowserOpen, setIsBrowserOpen] = useState(false);

  const handleFileInput = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files[0]) setPendingFile(files[0]);
    e.target.value = '';
  }, []);

  const handleConfirm = useCallback((options: UploadOptions) => {
    if (pendingFile) {
      onVideoUpload(pendingFile, options);
      setPendingFile(null);
    } else if (pendingDropboxPath) {
      onDropboxAnalyze(pendingDropboxPath, options);
      setPendingDropboxPath(null);
    }
  }, [pendingFile, pendingDropboxPath, onVideoUpload, onDropboxAnalyze]);

  const handleCancel = useCallback(() => {
    setPendingFile(null);
    setPendingDropboxPath(null);
  }, []);

  const handleDropboxClick = useCallback(() => {
    if (dropboxStatus?.configured === false) {
      window.alert("Dropbox 연동 설정이 비어 있습니다. 서버의 Dropbox_App_Key와 Dropbox_App_Secret을 확인하세요.");
      return;
    }
    if (!dropboxStatus?.connected) {
      window.location.href = `${API_BASE}/auth/dropbox/connect`;
    } else {
      setIsBrowserOpen(true);
    }
  }, [dropboxStatus]);

  const handleDropboxSelect = useCallback((path: string) => {
    setIsBrowserOpen(false);
    setPendingDropboxPath(path);
  }, []);

  return (
    <>
      <div className="flex items-center gap-2">
        <button
          onClick={() => inputRef.current?.click()}
          disabled={disabled}
          className={`
            flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-all duration-200
            bg-primary/10 hover:bg-primary/20 text-primary border border-primary/20 hover:border-primary/40
            ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
          `}
        >
          <Upload className="w-4 h-4" />
          영상 업로드
        </button>

        <button
          onClick={handleDropboxClick}
          disabled={disabled}
          className={`
            flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-all duration-200
            border
            ${dropboxStatus?.connected
              ? 'bg-blue-500/10 hover:bg-blue-500/20 text-blue-400 border-blue-500/20 hover:border-blue-500/40'
              : 'bg-muted/50 hover:bg-muted text-muted-foreground border-border hover:border-border/80'
            }
            ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
          `}
          title={dropboxStatus?.connected ? `${dropboxStatus.account_name}` : "Dropbox 연결"}
        >
          <DropboxIcon className="w-4 h-4" />
          {dropboxStatus?.connected ? "Dropbox" : "Dropbox 연결"}
        </button>
      </div>

      <input
        ref={inputRef}
        type="file"
        accept="video/*"
        onChange={handleFileInput}
        className="hidden"
        disabled={disabled}
      />

      <UploadModal
        file={pendingFile}
        dropboxPath={pendingDropboxPath}
        onConfirm={handleConfirm}
        onCancel={handleCancel}
      />

      {dropboxStatus?.connected && (
        <DropboxBrowser
          open={isBrowserOpen}
          accountName={dropboxStatus.account_name ?? ""}
          onSelect={handleDropboxSelect}
          onClose={() => setIsBrowserOpen(false)}
        />
      )}
    </>
  );
}

function DropboxIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor">
      <path d="M6 2L0 6l6 4-6 4 6 4 6-4-6-4 6-4L6 2zm12 0l-6 4 6 4-6 4 6 4 6-4-6-4 6-4-6-4zM6 16.5L12 21l6-4.5-6-4-6 4z" />
    </svg>
  );
}

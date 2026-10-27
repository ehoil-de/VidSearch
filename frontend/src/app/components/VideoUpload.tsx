import { Upload } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { UploadModal, type UploadOptions } from "./UploadModal";
import { DropboxBrowser } from "./DropboxBrowser";
import { GoogleDriveBrowser } from "./GoogleDriveBrowser";
import type { Folder } from "../types";

const API_BASE = "/api";

interface CloudStatus {
  connected: boolean;
  configured?: boolean;
  account_name?: string;
}

interface VideoUploadProps {
  onVideoUpload: (file: File, options: UploadOptions) => void;
  onDropboxAnalyze: (dropboxPath: string, options: UploadOptions) => void;
  onGoogleDriveAnalyze: (file: { id: string; name: string }, options: UploadOptions) => void;
  folders: Folder[];
  selectedFolderId?: string | null;
  dropboxStatus: CloudStatus | null;
  googleDriveStatus: CloudStatus | null;
  onDropboxStatusChange: () => void;
  onGoogleDriveStatusChange: () => void;
  disabled?: boolean;
}

export function VideoUpload({
  onVideoUpload,
  onDropboxAnalyze,
  onGoogleDriveAnalyze,
  folders,
  selectedFolderId,
  dropboxStatus,
  googleDriveStatus,
  onDropboxStatusChange,
  onGoogleDriveStatusChange,
  disabled,
}: VideoUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [pendingCloudPath, setPendingCloudPath] = useState<string | null>(null);
  const [pendingCloudLabel, setPendingCloudLabel] = useState<string | null>(null);
  const [pendingProvider, setPendingProvider] = useState<"dropbox" | "google_drive" | null>(null);
  const [pendingDriveFile, setPendingDriveFile] = useState<{ id: string; name: string } | null>(null);
  const [isBrowserOpen, setIsBrowserOpen] = useState(false);
  const [isGoogleDriveBrowserOpen, setIsGoogleDriveBrowserOpen] = useState(false);

  const handleFileInput = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files[0]) setPendingFile(files[0]);
    e.target.value = '';
  }, []);

  const handleConfirm = useCallback((options: UploadOptions) => {
    if (pendingFile) {
      onVideoUpload(pendingFile, options);
      setPendingFile(null);
    } else if (pendingCloudPath && pendingProvider === "dropbox") {
      onDropboxAnalyze(pendingCloudPath, options);
      setPendingCloudPath(null);
      setPendingCloudLabel(null);
      setPendingProvider(null);
    } else if (pendingDriveFile && pendingProvider === "google_drive") {
      onGoogleDriveAnalyze(pendingDriveFile, options);
      setPendingDriveFile(null);
      setPendingCloudPath(null);
      setPendingCloudLabel(null);
      setPendingProvider(null);
    }
  }, [onDropboxAnalyze, onGoogleDriveAnalyze, onVideoUpload, pendingCloudPath, pendingDriveFile, pendingFile, pendingProvider]);

  const handleCancel = useCallback(() => {
    setPendingFile(null);
    setPendingCloudPath(null);
    setPendingCloudLabel(null);
    setPendingProvider(null);
    setPendingDriveFile(null);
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
    setPendingCloudPath(path);
    setPendingCloudLabel("Dropbox");
    setPendingProvider("dropbox");
  }, []);

  const handleGoogleDriveClick = useCallback(() => {
    if (googleDriveStatus?.configured === false) {
      window.alert("Google Drive 연동 설정이 비어 있습니다. 서버의 GOOGLE_DRIVE_CLIENT_ID와 GOOGLE_DRIVE_CLIENT_SECRET을 확인하세요.");
      return;
    }
    if (!googleDriveStatus?.connected) {
      window.location.href = `${API_BASE}/auth/google-drive/connect`;
    } else {
      setIsGoogleDriveBrowserOpen(true);
    }
  }, [googleDriveStatus]);

  const handleGoogleDriveSelect = useCallback((file: { id: string; name: string }) => {
    setIsGoogleDriveBrowserOpen(false);
    setPendingDriveFile(file);
    setPendingCloudPath(file.name);
    setPendingCloudLabel("Google Drive");
    setPendingProvider("google_drive");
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

        <button
          onClick={handleGoogleDriveClick}
          disabled={disabled}
          className={`
            flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-all duration-200
            border
            ${googleDriveStatus?.connected
              ? 'bg-green-500/10 hover:bg-green-500/20 text-green-500 border-green-500/20 hover:border-green-500/40'
              : 'bg-muted/50 hover:bg-muted text-muted-foreground border-border hover:border-border/80'
            }
            ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
          `}
          title={googleDriveStatus?.connected ? `${googleDriveStatus.account_name}` : "Google Drive 연결"}
        >
          <GoogleDriveIcon className="w-4 h-4" />
          {googleDriveStatus?.connected ? "Drive" : "Drive 연결"}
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
        key={`${selectedFolderId ?? "unfiled"}-${pendingFile?.name ?? pendingCloudPath ?? ""}`}
        file={pendingFile}
        cloudPath={pendingCloudPath}
        cloudLabel={pendingCloudLabel}
        folders={folders}
        defaultFolderId={selectedFolderId}
        onConfirm={handleConfirm}
        onCancel={handleCancel}
      />

      {dropboxStatus?.connected && (
        <DropboxBrowser
          open={isBrowserOpen}
          accountName={dropboxStatus.account_name ?? ""}
          onSelect={handleDropboxSelect}
          onClose={() => setIsBrowserOpen(false)}
          onDisconnect={onDropboxStatusChange}
        />
      )}

      {googleDriveStatus?.connected && (
        <GoogleDriveBrowser
          open={isGoogleDriveBrowserOpen}
          accountName={googleDriveStatus.account_name ?? ""}
          onSelect={handleGoogleDriveSelect}
          onClose={() => setIsGoogleDriveBrowserOpen(false)}
          onDisconnect={onGoogleDriveStatusChange}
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

function GoogleDriveIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M8.5 3h7l8.5 14.7-3.5 6.1L12 9.1 3.5 23.8 0 17.7 8.5 3z" />
      <path d="M8.5 3 12 9.1 3.5 23.8H0L8.5 3z" opacity=".72" />
      <path d="M15.5 3 24 17.7h-7L8.5 3h7z" opacity=".86" />
      <path d="M3.5 23.8 7 17.7h17l-3.5 6.1h-17z" opacity=".58" />
    </svg>
  );
}

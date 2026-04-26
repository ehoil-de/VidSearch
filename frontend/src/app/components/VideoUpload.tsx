import { Upload } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { UploadModal, type UploadOptions } from "./UploadModal";

interface VideoUploadProps {
  onVideoUpload: (file: File, options: UploadOptions) => void;
  disabled?: boolean;
}

export function VideoUpload({ onVideoUpload, disabled }: VideoUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);

  const handleFileInput = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files[0]) setPendingFile(files[0]);
    e.target.value = '';
  }, []);

  const handleConfirm = useCallback((options: UploadOptions) => {
    if (pendingFile) {
      onVideoUpload(pendingFile, options);
      setPendingFile(null);
    }
  }, [pendingFile, onVideoUpload]);

  const handleCancel = useCallback(() => {
    setPendingFile(null);
  }, []);

  return (
    <>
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
        onConfirm={handleConfirm}
        onCancel={handleCancel}
      />
    </>
  );
}

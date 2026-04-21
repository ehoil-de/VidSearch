import { Upload } from "lucide-react";
import { useCallback, useRef } from "react";

interface VideoUploadProps {
  onVideoUpload: (file: File) => void;
  disabled?: boolean;
}

export function VideoUpload({ onVideoUpload, disabled }: VideoUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFileInput = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files[0]) onVideoUpload(files[0]);
    e.target.value = '';
  }, [onVideoUpload]);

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
    </>
  );
}

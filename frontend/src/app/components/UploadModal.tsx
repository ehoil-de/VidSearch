import { useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";
import { Input } from "./ui/input";
import type { Folder } from "../types";

const LANGUAGES = [
  { code: "en", label: "영어 (English)" },
  { code: "zh", label: "중국어 (Chinese)" },
  { code: "hi", label: "힌디어 (Hindi)" },
  { code: "es", label: "스페인어 (Spanish)" },
  { code: "ar", label: "아랍어 (Arabic)" },
  { code: "pt", label: "포르투갈어 (Portuguese)" },
  { code: "id", label: "인도네시아어 (Indonesian)" },
  { code: "ja", label: "일본어 (Japanese)" },
  { code: "ko", label: "한국어 (Korean)" },
  { code: "de", label: "독일어 (German)" },
  { code: "fr", label: "프랑스어 (French)" },
  { code: "ru", label: "러시아어 (Russian)" },
  { code: "vi", label: "베트남어 (Vietnamese)" },
  { code: "th", label: "태국어 (Thai)" },
  { code: "tr", label: "터키어 (Turkish)" },
];

export interface UploadOptions {
  transcribe: boolean;
  audioFormat: 'mp3' | 'wav';
  language: string;
  analysisLanguage: string;
  prompt: string;
  note: string;
  folderId: string | null;
}

interface UploadModalProps {
  file: File | null;
  cloudPath?: string | null;
  cloudLabel?: string | null;
  folders: Folder[];
  defaultFolderId?: string | null;
  onConfirm: (options: UploadOptions) => void;
  onCancel: () => void;
}

export function UploadModal({ file, cloudPath, cloudLabel, folders, defaultFolderId, onConfirm, onCancel }: UploadModalProps) {
  const [transcribe, setTranscribe] = useState(true);
  const [audioFormat, setAudioFormat] = useState<'mp3' | 'wav'>('mp3');
  const [language, setLanguage] = useState("en");
  const [analysisLanguage, setAnalysisLanguage] = useState("en");
  const [prompt, setPrompt] = useState("");
  const [note, setNote] = useState("");
  const [folderId, setFolderId] = useState(defaultFolderId ?? "");

  const handleConfirm = () => {
    onConfirm({ transcribe, audioFormat, language, analysisLanguage, prompt, note, folderId: folderId || null });
    setTranscribe(true);
    setAudioFormat('mp3');
    setLanguage("en");
    setAnalysisLanguage("en");
    setPrompt("");
    setNote("");
    setFolderId(defaultFolderId ?? "");
  };

  const isOpen = !!file || !!cloudPath;
  const displayName = file?.name ?? (cloudPath ? cloudPath.split("/").pop() : null);
  const title = cloudPath ? `${cloudLabel ?? "클라우드"} 분석` : "영상 업로드";

  return (
    <Dialog open={isOpen} onOpenChange={(open) => { if (!open) onCancel(); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="text-base font-semibold">{title}</DialogTitle>
          {displayName && (
            <p className="text-sm text-muted-foreground truncate">{displayName}</p>
          )}
        </DialogHeader>

        <div className="space-y-5 py-2">
          <div className="space-y-1.5">
            <label className="text-sm font-medium">저장 위치</label>
            <select
              value={folderId}
              onChange={(e) => setFolderId(e.target.value)}
              className="w-full h-9 px-3 rounded-md border border-border bg-background text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            >
              <option value="">Unfiled</option>
              {folders.map(folder => (
                <option key={folder.id} value={folder.id}>{folder.name}</option>
              ))}
            </select>
          </div>

          {/* 전사 여부 */}
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm font-medium">음성 전사</p>
              <p className="text-xs text-muted-foreground">Whisper로 음성을 텍스트로 변환합니다</p>
            </div>
            <button
              onClick={() => setTranscribe(prev => !prev)}
              className={`relative flex-shrink-0 w-11 h-6 rounded-full transition-colors duration-200 ${transcribe ? 'bg-primary' : 'bg-muted-foreground/30'}`}
            >
              <span className={`absolute top-1 w-4 h-4 bg-white rounded-full shadow transition-all duration-200 ${transcribe ? 'left-6' : 'left-1'}`} />
            </button>
          </div>

          {transcribe ? (
            <>
              {/* 음성 파일 형식 */}
              <div className="space-y-1.5">
                <label className="text-sm font-medium">음성 파일 형식</label>
                <div className="flex gap-2">
                  {(['mp3', 'wav'] as const).map(fmt => (
                    <button
                      key={fmt}
                      onClick={() => setAudioFormat(fmt)}
                      className={`flex-1 py-1.5 text-sm rounded-md border transition-colors ${audioFormat === fmt ? 'bg-primary text-primary-foreground border-primary' : 'border-border hover:bg-muted'}`}
                    >
                      {fmt.toUpperCase()}
                      <span className="ml-1.5 text-xs opacity-70">
                        {fmt === 'mp3' ? '(권장, ~87분/20MB)' : '(무손실, ~10분/20MB)'}
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              {/* 전사 언어 */}
              <div className="space-y-1.5">
                <label className="text-sm font-medium">전사 언어</label>
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="w-full h-9 px-3 rounded-md border border-border bg-background text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                >
                  {LANGUAGES.map(lang => (
                    <option key={lang.code} value={lang.code}>{lang.label}</option>
                  ))}
                </select>
              </div>

              {/* 요약/키워드 언어 */}
              <div className="space-y-1.5">
                <label className="text-sm font-medium">요약/키워드 언어</label>
                <select
                  value={analysisLanguage}
                  onChange={(e) => setAnalysisLanguage(e.target.value)}
                  className="w-full h-9 px-3 rounded-md border border-border bg-background text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                >
                  {LANGUAGES.map(lang => (
                    <option key={lang.code} value={lang.code}>{lang.label}</option>
                  ))}
                </select>
              </div>

              {/* 전사 힌트 */}
              <div className="space-y-1.5">
                <label className="text-sm font-medium">힌트 (선택)</label>
                <Input
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  placeholder="영상 내용에 대한 힌트를 입력하면 전사 정확도가 높아집니다"
                  className="text-sm"
                />
              </div>
            </>
          ) : (
            /* 영상 정보 */
            <div className="space-y-1.5">
              <label className="text-sm font-medium">영상 정보 (선택)</label>
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="영상에 대한 설명을 입력하세요"
                rows={4}
                className="w-full px-3 py-2 rounded-md border border-border bg-background text-sm resize-none focus:outline-none focus:ring-1 focus:ring-primary/50"
              />
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <button
            onClick={onCancel}
            className="px-4 py-2 text-sm rounded-lg border border-border hover:bg-muted transition-colors"
          >
            취소
          </button>
          <button
            onClick={handleConfirm}
            className="px-4 py-2 text-sm rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            {cloudPath ? "분석 시작" : "업로드 시작"}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

import { useMemo, useState } from "react";
import type { ClipDraft, Folder } from "../types";
import { Scissors, Sparkles, Trash2, X } from "lucide-react";

interface ClipDraftTrayProps {
  drafts: ClipDraft[];
  folders: Folder[];
  selectedFolderId: string;
  onRemove: (draftId: string) => void;
  onClear: () => void;
  onCreate: (payload: { title: string; description: string; folderId: string | null; useAi: boolean }) => Promise<void>;
}

function formatTime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function ClipDraftTray({ drafts, folders, selectedFolderId, onRemove, onClear, onCreate }: ClipDraftTrayProps) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [folderId, setFolderId] = useState(selectedFolderId === "all" || selectedFolderId === "unfiled" ? "" : selectedFolderId);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const canCreateManual = drafts.length > 0 && (!!title.trim() || !!description.trim());
  const combinedText = useMemo(() => drafts.map(draft => draft.transcriptText).join(" "), [drafts]);

  const submit = async (useAi: boolean) => {
    if (drafts.length === 0) return;
    setLoading(true);
    setError(null);
    try {
      await onCreate({
        title: title.trim(),
        description: description.trim(),
        folderId: folderId || null,
        useAi,
      });
      setTitle("");
      setDescription("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "클립 라이브러리 생성에 실패했습니다.");
    } finally {
      setLoading(false);
    }
  };

  if (drafts.length === 0) {
    return (
      <div className="fixed bottom-4 right-4 z-50 hidden w-80 rounded-lg border border-border bg-card shadow-xl md:block">
        <div className="flex items-center gap-2 px-4 py-3 text-sm text-muted-foreground">
          <Scissors className="h-4 w-4 text-primary" />
          선택한 클립이 없습니다
        </div>
      </div>
    );
  }

  return (
    <div className="fixed bottom-4 right-4 z-50 w-[calc(100vw-2rem)] max-w-md rounded-lg border border-border bg-card shadow-xl">
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <div className="flex items-center gap-2">
          <Scissors className="h-4 w-4 text-primary" />
          <span className="text-sm font-medium">클립 묶음</span>
          <span className="rounded-full bg-primary/10 px-2 py-0.5 text-xs text-primary">{drafts.length}</span>
        </div>
        <button
          onClick={onClear}
          className="flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
          title="비우기"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="max-h-60 overflow-y-auto p-3 space-y-2">
        {drafts.map((draft) => (
          <div key={draft.id} className="flex gap-3 rounded-md bg-muted p-2">
            <div className="h-12 w-20 shrink-0 overflow-hidden rounded bg-background">
              {draft.thumbnailUrl ? (
                <img src={draft.thumbnailUrl} alt={draft.videoFilename} className="h-full w-full object-cover" />
              ) : (
                <div className="flex h-full w-full items-center justify-center">
                  <Scissors className="h-5 w-5 text-foreground/20" />
                </div>
              )}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium">{draft.videoFilename}</p>
              <p className="font-mono text-xs text-primary">{formatTime(draft.startTime)} - {formatTime(draft.endTime)}</p>
              <p className="line-clamp-2 text-xs text-muted-foreground">{draft.transcriptText || "자막 없음"}</p>
            </div>
            <button
              onClick={() => onRemove(draft.id)}
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-red-500/10 hover:text-red-500"
              title="제거"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>

      <div className="border-t border-border p-3 space-y-2">
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="라이브러리 제목"
          className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
        />
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder={combinedText ? "직접 설명을 입력하거나 AI 분석으로 생성" : "설명"}
          className="h-20 w-full resize-none rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
        />
        <select
          value={folderId}
          onChange={(e) => setFolderId(e.target.value)}
          className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
        >
          <option value="">Unfiled</option>
          {folders.map(folder => (
            <option key={folder.id} value={folder.id}>{folder.name}</option>
          ))}
        </select>
        {error && <p className="text-xs text-red-500">{error}</p>}
        <div className="flex justify-end gap-2">
          <button
            onClick={() => submit(true)}
            disabled={loading || drafts.length === 0}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-2 text-sm hover:bg-muted disabled:opacity-40"
          >
            <Sparkles className="h-4 w-4" />
            AI 생성
          </button>
          <button
            onClick={() => submit(false)}
            disabled={loading || !canCreateManual}
            className="rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
          >
            생성
          </button>
        </div>
      </div>
    </div>
  );
}

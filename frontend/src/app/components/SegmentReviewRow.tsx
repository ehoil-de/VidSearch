import { useState } from "react";
import { Check, Pencil, RotateCcw, Save, Scissors, X } from "lucide-react";
import type { ReviewStatus, ReviewSummary, Segment } from "../types";

const API_BASE = "/api";

const STATUS_LABEL: Record<ReviewStatus, string> = {
  auto: "자동",
  edited: "수정됨",
  approved: "승인",
};

const STATUS_STYLE: Record<ReviewStatus, string> = {
  auto: "border-border text-muted-foreground",
  edited: "border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400",
  approved: "border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
};

export interface ReviewResponse {
  segment: Segment;
  review: ReviewSummary;
}

interface SegmentReviewRowProps {
  videoId: string;
  segment: Segment;
  timeLabel: string;
  focused: boolean;
  children: React.ReactNode; // 검색어 하이라이트가 적용된 본문
  onReviewed: (result: ReviewResponse) => void;
  onDraftClip: () => void;
  rowRef?: React.Ref<HTMLDivElement>;
}

async function reviewRequest(url: string, init?: RequestInit): Promise<ReviewResponse> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail ?? "검수 요청에 실패했습니다.");
  }
  return response.json();
}

export function SegmentReviewRow({ videoId, segment, timeLabel, focused, children, onReviewed, onDraftClip, rowRef }: SegmentReviewRowProps) {
  const status = segment.review_status ?? "auto";
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(segment.text.trim());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const segmentUrl = `${API_BASE}/videos/${videoId}/segments/${segment.id}`;

  const run = async (request: () => Promise<ReviewResponse>) => {
    setBusy(true);
    setError(null);
    try {
      onReviewed(await request());
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "검수 요청에 실패했습니다.");
    } finally {
      setBusy(false);
    }
  };

  const save = () => run(() => reviewRequest(segmentUrl, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    // 편집을 시작할 때 본 텍스트를 함께 보내 다른 곳의 수정과 충돌하면 409로 막는다.
    body: JSON.stringify({ text: draft, base_text: segment.text }),
  }));
  const approve = () => run(() => reviewRequest(`${segmentUrl}/approve`, { method: "POST" }));
  const revert = () => run(() => reviewRequest(`${segmentUrl}/revert`, { method: "POST" }));

  const startEdit = () => {
    setDraft(segment.text.trim());
    setError(null);
    setEditing(true);
  };

  const iconButton = "w-8 h-8 flex items-center justify-center rounded-md border border-border text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors shrink-0 disabled:opacity-50 disabled:pointer-events-none";

  return (
    <div
      ref={rowRef}
      className={`flex gap-3 group rounded-md p-2 -mx-2 transition-colors ${
        focused ? "bg-primary/15 ring-1 ring-primary/30" : "hover:bg-foreground/[0.03]"
      }`}
    >
      <div className="shrink-0 w-20 space-y-1">
        <span className="block text-xs text-primary font-mono mt-0.5">{timeLabel}</span>
        <span className={`inline-block rounded-full border px-1.5 py-0.5 text-[10px] leading-none ${STATUS_STYLE[status]}`}>
          {STATUS_LABEL[status]}
        </span>
      </div>

      <div className="flex-1 min-w-0">
        {editing ? (
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) save();
              if (e.key === "Escape") setEditing(false);
            }}
            rows={Math.min(6, Math.max(2, Math.ceil(draft.length / 60)))}
            autoFocus
            aria-label="세그먼트 텍스트 수정"
            className="w-full resize-y rounded-md border border-border bg-background px-2 py-1.5 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
          />
        ) : (
          <p className="text-sm text-muted-foreground leading-relaxed">{children}</p>
        )}
        {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
      </div>

      <div className="flex gap-1.5 shrink-0">
        {editing ? (
          <>
            <button onClick={save} disabled={busy || !draft.trim()} className={iconButton} title="저장 (Ctrl+Enter)">
              <Save className="w-4 h-4" />
            </button>
            <button onClick={() => setEditing(false)} disabled={busy} className={iconButton} title="취소 (Esc)">
              <X className="w-4 h-4" />
            </button>
          </>
        ) : (
          <>
            <button onClick={startEdit} disabled={busy} className={iconButton} title="텍스트 수정">
              <Pencil className="w-4 h-4" />
            </button>
            <button
              onClick={approve}
              disabled={busy || status === "approved"}
              className={iconButton}
              title={status === "approved" ? "승인된 구간" : "검수 완료로 승인"}
            >
              <Check className="w-4 h-4" />
            </button>
            {status !== "auto" && (
              <button onClick={revert} disabled={busy} className={iconButton} title="모델 원문으로 되돌리기">
                <RotateCcw className="w-4 h-4" />
              </button>
            )}
            <button onClick={onDraftClip} className={iconButton} title="클립 묶음에 담기">
              <Scissors className="w-4 h-4" />
            </button>
          </>
        )}
      </div>
    </div>
  );
}

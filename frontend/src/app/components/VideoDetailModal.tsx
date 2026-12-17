import { useEffect, useMemo, useRef, useState } from "react";
import type { ClipDraft, ClipRange, ReviewErrorCategory, ReviewMetrics, Video, Segment } from "../types";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";
import { Separator } from "./ui/separator";
import { ScrollArea } from "./ui/scroll-area";
import { ChevronDown, Clock, Download, FileVideo, Search, Sparkles } from "lucide-react";
import { SegmentReviewRow, type ReviewResponse } from "./SegmentReviewRow";

const EXPORT_FORMATS = [
  { format: "srt", label: "SRT" },
  { format: "vtt", label: "VTT" },
  { format: "json", label: "JSON" },
] as const;

const ERROR_CATEGORY_LABELS: Record<ReviewErrorCategory, string> = {
  spacing: "띄어쓰기",
  punctuation: "문장부호·대소문자",
  number: "숫자",
  latin: "영문",
  other: "그 외 글자",
};

const percent = (value: number | null) => (value === null ? "-" : `${(value * 100).toFixed(1)}%`);

type SectionKey = "metadata" | "analysis" | "segments" | "fullText";

interface VideoDetailModalProps {
  video: Video | null;
  focusedClipRange?: ClipRange | null;
  open: boolean;
  onClose: () => void;
  onClipDraftAdd: (draft: ClipDraft) => void;
  onVideoUpdate?: (video: Video) => void;
}

function formatTime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function formatFileSize(bytes: number): string {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i];
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function HighlightedText({ text, query }: { text: string; query: string }) {
  const normalizedQuery = query.trim();
  if (!normalizedQuery) return <>{text}</>;

  const parts = text.split(new RegExp(`(${escapeRegExp(normalizedQuery)})`, "gi"));
  return (
    <>
      {parts.map((part, index) =>
        part.toLowerCase() === normalizedQuery.toLowerCase() ? (
          <mark key={index} className="rounded bg-primary/20 px-0.5 text-primary">
            {part}
          </mark>
        ) : (
          <span key={index}>{part}</span>
        )
      )}
    </>
  );
}

function SectionHeader({
  title,
  subtitle,
  icon,
  open,
  onToggle,
  action,
}: {
  title: string;
  subtitle?: string;
  icon?: React.ReactNode;
  open: boolean;
  onToggle: () => void;
  action?: React.ReactNode;
}) {
  return (
    <div className="mb-3 flex items-center justify-between gap-3">
      <button
        onClick={onToggle}
        className="flex min-w-0 items-center gap-2 text-left text-lg hover:text-primary transition-colors"
      >
        {icon ?? <span className="w-1 h-5 bg-primary rounded-full" />}
        <span>{title}</span>
        {subtitle && (
          <span className="text-sm text-muted-foreground font-normal ml-1">{subtitle}</span>
        )}
        <ChevronDown className={`w-4 h-4 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {action}
    </div>
  );
}

export function VideoDetailModal({ video, focusedClipRange, open, onClose, onClipDraftAdd, onVideoUpdate }: VideoDetailModalProps) {
  const [segmentQuery, setSegmentQuery] = useState("");
  const [openSections, setOpenSections] = useState<Record<SectionKey, boolean>>({
    metadata: true,
    analysis: false,
    segments: false,
    fullText: false,
  });
  const focusedSegmentRef = useRef<HTMLDivElement | null>(null);
  const [loadedMetrics, setLoadedMetrics] = useState<{ videoId: string; metrics: ReviewMetrics | null } | null>(null);
  const videoId = video?.id;
  // 다른 영상의 지표가 잠깐이라도 보이지 않게 영상 ID가 같을 때만 쓴다.
  const reviewMetrics = loadedMetrics && loadedMetrics.videoId === videoId ? loadedMetrics.metrics : null;
  const segmentsVisible = openSections.segments || !!focusedClipRange;
  // 검수 집계나 전사 텍스트가 바뀌면 지표를 다시 불러온다.
  const reviewKey = video?.result?.review ? `${JSON.stringify(video.result.review)}:${video.result.text}` : "";

  const visibleSegments = useMemo(() => {
    const query = segmentQuery.trim().toLowerCase();
    if (!video?.result?.segments) return [];
    if (focusedClipRange) return video.result.segments;
    if (!query) return video.result.segments;
    return video.result.segments.filter(segment => segment.text.toLowerCase().includes(query));
  }, [focusedClipRange, segmentQuery, video]);

  useEffect(() => {
    if (!open || !videoId || !segmentsVisible || !reviewKey) return;
    const controller = new AbortController();
    fetch(`/api/videos/${videoId}/review/metrics`, { signal: controller.signal })
      .then(response => (response.ok ? response.json() : null))
      .then((metrics: ReviewMetrics | null) => setLoadedMetrics({ videoId, metrics }))
      .catch(() => {
        if (!controller.signal.aborted) setLoadedMetrics({ videoId, metrics: null });
      });
    return () => controller.abort();
  }, [open, videoId, segmentsVisible, reviewKey]);

  const isFocusedSegment = (segment: Segment) => {
    if (!focusedClipRange) return false;
    return segment.start < focusedClipRange.endTime && segment.end > focusedClipRange.startTime;
  };

  useEffect(() => {
    if (!open || !focusedClipRange) return;
    window.setTimeout(() => {
      focusedSegmentRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
    }, 50);
  }, [focusedClipRange, open, video?.id]);

  const handleDraftClip = (segment: Segment) => {
    if (!video) return;
    onClipDraftAdd({
      id: `${video.id}:${segment.start.toFixed(3)}:${segment.end.toFixed(3)}`,
      videoId: video.id,
      videoFilename: video.filename,
      thumbnailUrl: video.result?.thumbnail_url ?? null,
      startTime: segment.start,
      endTime: segment.end,
      transcriptText: segment.text.trim(),
    });
  };

  // 검수 API 응답으로 해당 구간과 검수 집계만 바꿔 화면과 라이브러리 목록을 함께 갱신한다.
  const handleReviewed = ({ segment, review }: ReviewResponse) => {
    if (!video?.result) return;
    const segments = video.result.segments.map(item => (item.id === segment.id ? segment : item));
    onVideoUpdate?.({
      ...video,
      result: { ...video.result, segments, review, text: segments.map(item => item.text.trim()).filter(Boolean).join("\n") },
    });
  };

  const toggleSection = (section: SectionKey) => {
    setOpenSections(prev => ({ ...prev, [section]: !prev[section] }));
  };

  const handleClose = () => {
    setSegmentQuery("");
    setOpenSections({
      metadata: true,
      analysis: false,
      segments: false,
      fullText: false,
    });
    onClose();
  };

  if (!video) return null;

  return (
    <Dialog open={open} onOpenChange={(nextOpen) => { if (!nextOpen) handleClose(); }}>
      <DialogContent className="max-w-4xl bg-card border-border text-foreground max-h-[90vh]">
        <DialogHeader>
          <DialogTitle className="text-2xl tracking-wide flex items-center gap-3">
            <FileVideo className="w-6 h-6 text-primary" />
            {video.filename}
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-6 overflow-y-auto max-h-[calc(90vh-8rem)] pr-1">
          <div>
            <SectionHeader
              title="메타데이터"
              icon={<span className="w-1 h-5 bg-primary rounded-full" />}
              open={openSections.metadata}
              onToggle={() => toggleSection("metadata")}
            />
            {openSections.metadata && (
              <div className="grid grid-cols-3 gap-4 bg-muted rounded-lg p-4 border border-border">
                {video.result?.metadata?.duration !== undefined && (
                  <div>
                    <p className="text-xs text-muted-foreground mb-1">재생 시간</p>
                    <p className="text-sm flex items-center gap-1">
                      <Clock className="w-3.5 h-3.5 text-primary" />
                      {formatTime(video.result.metadata.duration)}
                    </p>
                  </div>
                )}
                {video.result?.metadata?.codec && (
                  <div>
                    <p className="text-xs text-muted-foreground mb-1">코덱</p>
                    <p className="text-sm">{video.result.metadata.codec}</p>
                  </div>
                )}
                {video.result?.metadata?.width && video.result?.metadata?.height && (
                  <div>
                    <p className="text-xs text-muted-foreground mb-1">해상도</p>
                    <p className="text-sm">{video.result.metadata.width}×{video.result.metadata.height}</p>
                  </div>
                )}
                <div>
                  <p className="text-xs text-muted-foreground mb-1">파일 크기</p>
                  <p className="text-sm">{formatFileSize(video.fileSize)}</p>
                </div>
                {video.result?.metadata?.source_path && (
                  <div className="col-span-3">
                    <p className="text-xs text-muted-foreground mb-1">파일 경로</p>
                    <p className="text-sm font-mono text-muted-foreground truncate">{video.result.metadata.source_path}</p>
                  </div>
                )}
              </div>
            )}
          </div>

          {video.result && (
            <>
              <Separator className="bg-border" />

              {/* LLM 분석 */}
              {(video.result.summary || (video.result.keywords && video.result.keywords.length > 0)) && (
                <>
                  <div>
                    <SectionHeader
                      title="AI 분석"
                      icon={<Sparkles className="w-4 h-4 text-primary" />}
                      open={openSections.analysis}
                      onToggle={() => toggleSection("analysis")}
                    />
                    {openSections.analysis && (
                      <div className="bg-muted rounded-lg border border-border p-4 space-y-3">
                      {video.result.summary && (
                        <p className="text-sm text-muted-foreground leading-relaxed">{video.result.summary}</p>
                      )}
                      {video.result.mvk && video.result.mvk.length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-1">
                          {video.result.mvk.map((kw, i) => (
                            <span key={i} className="text-xs bg-primary/20 text-primary font-medium rounded-full px-2.5 py-1">
                              ★ {kw}
                            </span>
                          ))}
                        </div>
                      )}
                      {video.result.keywords && video.result.keywords.length > 0 && (
                        <div className="flex flex-wrap gap-2">
                          {video.result.keywords
                            .filter(kw => !video.result!.mvk?.includes(kw))
                            .map((kw, i) => (
                              <span key={i} className="text-xs bg-primary/10 text-primary rounded-full px-2.5 py-1">
                                {kw}
                              </span>
                          ))}
                        </div>
                      )}
                      </div>
                    )}
                  </div>
                  <Separator className="bg-border" />
                </>
              )}

              {/* 전사 세그먼트 */}
              <div>
                <SectionHeader
                  title="전사 결과"
                  subtitle={
                    focusedClipRange
                      ? `(${formatTime(focusedClipRange.startTime)} - ${formatTime(focusedClipRange.endTime)} 위치)`
                      : segmentQuery.trim()
                        ? `(${visibleSegments.length}/${video.result.segments.length}개)`
                        : `(${video.result.segments.length}개 구간)`
                  }
                  open={openSections.segments || !!focusedClipRange}
                  onToggle={() => toggleSection("segments")}
                  action={
                    <div className="flex items-center gap-2 shrink-0">
                      {video.result.review && video.result.review.total > 0 && (
                        <span
                          className="text-xs text-muted-foreground"
                          title={`자동 ${video.result.review.auto} · 수정 ${video.result.review.edited} · 승인 ${video.result.review.approved}`}
                        >
                          검수 {video.result.review.edited + video.result.review.approved}/{video.result.review.total}
                        </span>
                      )}
                      {reviewMetrics && reviewMetrics.reviewed > 0 && (
                        <span
                          className="text-xs text-muted-foreground"
                          title={[
                            `검수한 ${reviewMetrics.reviewed}개 구간 중 ${reviewMetrics.changed}개를 사람이 수정`,
                            `글자 오류율(CER) ${percent(reviewMetrics.cer)}, 띄어쓰기·문장부호 제외 ${percent(reviewMetrics.normalized_cer)}`,
                            ...(Object.keys(ERROR_CATEGORY_LABELS) as ReviewErrorCategory[])
                              .filter(category => reviewMetrics.categories[category] > 0)
                              .map(category => `${ERROR_CATEGORY_LABELS[category]} ${reviewMetrics.categories[category]}건`),
                          ].join("\n")}
                        >
                          모델 오류 {reviewMetrics.changed}/{reviewMetrics.reviewed} · CER {percent(reviewMetrics.cer)}
                        </span>
                      )}
                      {EXPORT_FORMATS.map(({ format, label }) => (
                        <a
                          key={format}
                          href={`/api/videos/${video.id}/export?format=${format}`}
                          download
                          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors"
                          title={format === "json" ? "검수 상태와 모델 원문을 포함한 데이터셋" : `${label} 자막 파일`}
                        >
                          <Download className="w-3 h-3" />
                          {label}
                        </a>
                      ))}
                    </div>
                  }
                />
                {(openSections.segments || focusedClipRange) && (
                  <div className="bg-muted rounded-lg border border-border">
                    <div className="border-b border-border p-3">
                      <div className="relative">
                        <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                        <input
                          value={segmentQuery}
                          onChange={(e) => setSegmentQuery(e.target.value)}
                          disabled={!!focusedClipRange}
                          placeholder="전사 구간에서 단어 검색"
                          className="h-9 w-full rounded-md border border-border bg-background pl-9 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/50 disabled:opacity-60"
                        />
                      </div>
                      {focusedClipRange ? (
                        <p className="mt-2 text-xs text-muted-foreground">
                          전체 전사 결과에서 선택한 클립 구간으로 이동했습니다.
                        </p>
                      ) : segmentQuery.trim() && (
                        <p className="mt-2 text-xs text-muted-foreground">
                          {visibleSegments.length}개 구간이 일치합니다. 필요한 구간을 클립 묶음에 담을 수 있습니다.
                        </p>
                      )}
                    </div>
                    <ScrollArea className="h-96">
                    <div className="p-4 space-y-3">
                      {visibleSegments.map((segment: Segment) => (
                        <SegmentReviewRow
                          key={segment.id}
                          videoId={video.id}
                          segment={segment}
                          timeLabel={formatTime(segment.start)}
                          focused={isFocusedSegment(segment)}
                          rowRef={isFocusedSegment(segment) ? focusedSegmentRef : undefined}
                          onReviewed={handleReviewed}
                          onDraftClip={() => handleDraftClip(segment)}
                        >
                          <HighlightedText text={segment.text.trim()} query={segmentQuery} />
                        </SegmentReviewRow>
                      ))}
                      {visibleSegments.length === 0 && (
                        <p className="text-sm text-muted-foreground text-center py-8">
                          {segmentQuery.trim() ? "검색된 구간이 없습니다." : "전사된 내용이 없습니다."}
                        </p>
                      )}
                    </div>
                    </ScrollArea>
                  </div>
                )}
              </div>

              <Separator className="bg-border" />

              {/* 전체 텍스트 */}
              <div>
                <SectionHeader
                  title="전체 텍스트"
                  open={openSections.fullText}
                  onToggle={() => toggleSection("fullText")}
                />
                {openSections.fullText && (
                  <ScrollArea className="h-[65vh] bg-muted rounded-lg border border-border">
                    <div className="p-4 space-y-3">
                      {video.result.segments.map((segment: Segment) => (
                        <p key={segment.id} className="text-sm text-muted-foreground leading-relaxed">
                          {segment.text.trim()}
                        </p>
                      ))}
                    </div>
                  </ScrollArea>
                )}
              </div>
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

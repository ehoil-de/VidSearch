import { useCallback, useEffect, useMemo, useState } from "react";
import type { Clip, Folder, Video, Segment } from "../types";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";
import { Separator } from "./ui/separator";
import { ScrollArea } from "./ui/scroll-area";
import { BookmarkPlus, ChevronDown, Clock, FileVideo, Sparkles, Trash2, WandSparkles } from "lucide-react";

const API_BASE = "/api";

type SectionKey = "metadata" | "analysis" | "clips" | "segments" | "fullText";

interface VideoDetailModalProps {
  video: Video | null;
  folders: Folder[];
  open: boolean;
  onClose: () => void;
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

export function VideoDetailModal({ video, folders, open, onClose }: VideoDetailModalProps) {
  const [clips, setClips] = useState<Clip[]>([]);
  const [clipError, setClipError] = useState<string | null>(null);
  const [clipFolderId, setClipFolderId] = useState("");
  const [savingSegmentId, setSavingSegmentId] = useState<number | null>(null);
  const [isGenerationOpen, setIsGenerationOpen] = useState(false);
  const [generationDescription, setGenerationDescription] = useState("");
  const [generationError, setGenerationError] = useState<string | null>(null);
  const [generationLoading, setGenerationLoading] = useState(false);
  const [openSections, setOpenSections] = useState<Record<SectionKey, boolean>>({
    metadata: true,
    analysis: false,
    clips: true,
    segments: false,
    fullText: false,
  });

  const loadClips = useCallback(async (videoId: string) => {
    try {
      const res = await fetch(`${API_BASE}/videos/${videoId}/clips`);
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "클립 목록을 불러오지 못했습니다.");
      }
      setClips(await res.json());
      setClipError(null);
    } catch (e) {
      setClips([]);
      setClipError(e instanceof Error ? e.message : "클립 목록을 불러오지 못했습니다.");
    }
  }, []);

  useEffect(() => {
    if (open && video) {
      setClipFolderId(video.folderId ?? "");
      loadClips(video.id);
    } else {
      setClips([]);
      setClipError(null);
      setClipFolderId("");
      setSavingSegmentId(null);
      setIsGenerationOpen(false);
      setGenerationDescription("");
      setGenerationError(null);
      setGenerationLoading(false);
      setOpenSections({
        metadata: true,
        analysis: false,
        clips: true,
        segments: false,
        fullText: false,
      });
    }
  }, [loadClips, open, video]);

  const clipKeys = useMemo(() => {
    return new Set(clips.map((clip) => `${clip.start_time.toFixed(3)}:${clip.end_time.toFixed(3)}`));
  }, [clips]);

  const handleSaveClip = async (segment: Segment) => {
    if (!video) return;
    setSavingSegmentId(segment.id);
    setClipError(null);
    try {
      const res = await fetch(`${API_BASE}/clips`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_id: video.id,
          folder_id: clipFolderId || null,
          start_time: segment.start,
          end_time: segment.end,
        }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "클립 저장에 실패했습니다.");
      }
      const clip = await res.json();
      setClips(prev => [...prev, clip].sort((a, b) => a.start_time - b.start_time));
    } catch (e) {
      setClipError(e instanceof Error ? e.message : "클립 저장에 실패했습니다.");
    } finally {
      setSavingSegmentId(null);
    }
  };

  const libraryClip = useMemo(() => {
    return clips.find((clip) => !!clip.generated_at) ?? clips[0] ?? null;
  }, [clips]);

  const openGenerationDialog = () => {
    setGenerationDescription(libraryClip?.description ?? "");
    setGenerationError(null);
    setIsGenerationOpen(true);
  };

  const handleGenerateClip = async (useAi: boolean) => {
    if (!video) return;
    setGenerationLoading(true);
    setGenerationError(null);
    try {
      const res = await fetch(`${API_BASE}/clips/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_id: video.id,
          folder_id: clipFolderId || null,
          description: generationDescription,
          use_ai: useAi,
        }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "클립 라이브러리 생성에 실패했습니다.");
      }
      const payload = await res.json();
      setClips(payload.clips ?? []);
      setGenerationDescription(payload.library?.description ?? "");
      if (!useAi) {
        setIsGenerationOpen(false);
      }
    } catch (e) {
      setGenerationError(e instanceof Error ? e.message : "클립 라이브러리 생성에 실패했습니다.");
    } finally {
      setGenerationLoading(false);
    }
  };

  const handleDeleteClip = async (clipId: string) => {
    setClipError(null);
    try {
      const res = await fetch(`${API_BASE}/clips/${clipId}`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "클립 삭제에 실패했습니다.");
      }
      setClips(prev => prev.filter(clip => clip.id !== clipId));
    } catch (e) {
      setClipError(e instanceof Error ? e.message : "클립 삭제에 실패했습니다.");
    }
  };

  const toggleSection = (section: SectionKey) => {
    setOpenSections(prev => ({ ...prev, [section]: !prev[section] }));
  };

  if (!video) return null;

  return (
    <>
    <Dialog open={open} onOpenChange={onClose}>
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

              <div>
                <SectionHeader
                  title="저장된 클립"
                  subtitle={`(${clips.length}개)`}
                  open={openSections.clips}
                  onToggle={() => toggleSection("clips")}
                  action={
                    <button
                      onClick={openGenerationDialog}
                      disabled={clips.length === 0}
                      className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm text-muted-foreground hover:bg-primary/10 hover:text-primary transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                      title="저장된 클립 전체로 라이브러리 생성"
                    >
                      <WandSparkles className="w-4 h-4" />
                      {libraryClip?.generated_at ? "라이브러리 수정" : "라이브러리 생성"}
                    </button>
                  }
                />
                {openSections.clips && (
                  <div className="bg-muted rounded-lg border border-border p-3">
                  <div className="mb-3">
                    <label className="mb-1 block text-xs text-muted-foreground">클립 저장 위치</label>
                    <select
                      value={clipFolderId}
                      onChange={(e) => setClipFolderId(e.target.value)}
                      className="h-8 w-full rounded-md border border-border bg-background px-2 text-xs text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
                    >
                      <option value="">Unfiled</option>
                      {folders.map(folder => (
                        <option key={folder.id} value={folder.id}>{folder.name}</option>
                      ))}
                    </select>
                  </div>
                  {clipError && (
                    <p className="text-sm text-red-500 mb-2">{clipError}</p>
                  )}
                  {clips.length > 0 ? (
                    <div className="space-y-2">
                      {clips.map((clip) => (
                        <div key={clip.id} className="flex items-start gap-3 rounded-md bg-background/50 px-3 py-2">
                          <div className="flex-1 min-w-0 space-y-1">
                            <div className="flex items-center gap-2">
                              <span className="text-xs text-primary font-mono shrink-0">
                                {formatTime(clip.start_time)} - {formatTime(clip.end_time)}
                              </span>
                              {clip.title && (
                                <span className="text-xs text-foreground truncate">{clip.title}</span>
                              )}
                            </div>
                            <p className="text-sm text-muted-foreground leading-relaxed line-clamp-2">
                              {(clip.transcript_text || "저장된 자막이 없습니다.").trim()}
                            </p>
                            {clip.description && (
                              <p className="text-xs text-foreground/80 leading-relaxed line-clamp-2">
                                {clip.description}
                              </p>
                            )}
                          </div>
                          <button
                            onClick={() => handleDeleteClip(clip.id)}
                            className="w-7 h-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-red-500 hover:bg-red-500/10 transition-colors"
                            title="클립 삭제"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      전사 구간에서 저장 버튼을 눌러 클립을 만들 수 있습니다.
                    </p>
                  )}
                  </div>
                )}
              </div>

              <Separator className="bg-border" />

              {/* 전사 세그먼트 */}
              <div>
                <SectionHeader
                  title="전사 결과"
                  subtitle={`(${video.result.segments.length}개 구간)`}
                  open={openSections.segments}
                  onToggle={() => toggleSection("segments")}
                />
                {openSections.segments && (
                  <ScrollArea className="h-96 bg-muted rounded-lg border border-border">
                    <div className="p-4 space-y-3">
                      {video.result.segments.map((segment: Segment) => {
                        const isSaved = clipKeys.has(`${segment.start.toFixed(3)}:${segment.end.toFixed(3)}`);
                        return (
                          <div
                            key={segment.id}
                            className="flex gap-3 group hover:bg-foreground/[0.03] rounded-md p-2 -mx-2 transition-colors"
                          >
                            <span className="text-xs text-primary font-mono mt-0.5 shrink-0 w-20">
                              {formatTime(segment.start)}
                            </span>
                            <p className="text-sm text-muted-foreground leading-relaxed flex-1">
                              {segment.text.trim()}
                            </p>
                            <button
                              onClick={() => handleSaveClip(segment)}
                              disabled={isSaved || savingSegmentId === segment.id}
                              className="w-8 h-8 flex items-center justify-center rounded-md border border-border text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
                              title={isSaved ? "이미 저장된 클립" : "클립 저장"}
                            >
                              <BookmarkPlus className="w-4 h-4" />
                            </button>
                          </div>
                        );
                      })}
                      {video.result.segments.length === 0 && (
                        <p className="text-sm text-muted-foreground text-center py-8">
                          전사된 내용이 없습니다.
                        </p>
                      )}
                    </div>
                  </ScrollArea>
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
    <Dialog open={isGenerationOpen} onOpenChange={(nextOpen) => { if (!nextOpen) setIsGenerationOpen(false); }}>
      <DialogContent className="max-w-2xl bg-card border-border text-foreground">
        <DialogHeader>
          <DialogTitle className="text-xl tracking-wide flex items-center gap-2">
            <WandSparkles className="w-5 h-5 text-primary" />
            클립 라이브러리 생성
          </DialogTitle>
        </DialogHeader>

        {isGenerationOpen && (
          <div className="space-y-4">
            <div className="rounded-lg border border-border bg-muted p-3 space-y-2">
              <p className="text-xs text-primary font-mono">
                저장된 클립 {clips.length}개
              </p>
              <p className="text-sm text-muted-foreground leading-relaxed max-h-32 overflow-y-auto">
                {clips
                  .map((clip) => `[${formatTime(clip.start_time)} - ${formatTime(clip.end_time)}] ${(clip.transcript_text || "").trim()}`)
                  .filter((line) => line.trim())
                  .join("\n") || "저장된 자막이 없습니다."}
              </p>
            </div>

            {libraryClip?.title && (
              <div className="rounded-lg border border-border bg-background/50 p-3 space-y-2">
                <p className="text-sm font-medium">{libraryClip.title}</p>
                {libraryClip.description && (
                  <p className="text-sm text-muted-foreground leading-relaxed">{libraryClip.description}</p>
                )}
                {libraryClip.keywords && libraryClip.keywords.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {libraryClip.keywords.map((keyword) => (
                      <span key={keyword} className="text-xs bg-primary/10 text-primary rounded-full px-2 py-0.5">
                        {keyword}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div>
              <label className="text-sm text-muted-foreground mb-2 block">저장 위치</label>
              <select
                value={clipFolderId}
                onChange={(e) => setClipFolderId(e.target.value)}
                className="mb-4 h-9 w-full rounded-md border border-border bg-background px-3 text-sm text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
              >
                <option value="">Unfiled</option>
                {folders.map(folder => (
                  <option key={folder.id} value={folder.id}>{folder.name}</option>
                ))}
              </select>
              <label className="text-sm text-muted-foreground mb-2 block">직접 설명</label>
              <textarea
                value={generationDescription}
                onChange={(e) => setGenerationDescription(e.target.value)}
                placeholder="이 클립을 라이브러리에 어떤 설명으로 저장할지 입력하세요."
                className="w-full h-28 bg-muted border border-border rounded-lg px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground resize-none focus:outline-none focus:border-primary/50"
              />
            </div>

            {generationError && (
              <p className="text-sm text-red-500">{generationError}</p>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setIsGenerationOpen(false)}
                className="px-4 py-2 text-sm rounded-lg border border-border hover:bg-muted transition-colors"
              >
                닫기
              </button>
              <button
                onClick={() => handleGenerateClip(true)}
                disabled={generationLoading || clips.length === 0}
                className="inline-flex items-center gap-2 px-4 py-2 text-sm rounded-lg border border-border hover:bg-muted transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <Sparkles className="w-4 h-4" />
                AI 분석
              </button>
              <button
                onClick={() => handleGenerateClip(false)}
                disabled={generationLoading || !generationDescription.trim()}
                className="px-4 py-2 text-sm rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              >
                생성
              </button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
    </>
  );
}
